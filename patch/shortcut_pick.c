/* Shortcut, Pinned App and Centre + Return (settings.c ringnav_display): the fixed
 * targets in the order the row once cycled them, then the card's apps by name, then its games by
 * name (addon_sorted), the chosen one checked. Pinned App has its own fixed choices.
 * A row's ctx: a fixed value, or PICK_SLOT + an app's slot, which stays its app's. */
#include "navigation.h"

#define PICK_SLOT 32

static int pick(void *ctx, int sub) {
    int pinned = sub == DISPLAY_PINNED;
    int c = (int)(long)ctx;
    const char *id = c >= PICK_SLOT ? addon_slot_id(c - PICK_SLOT) : (void *)0;
    if (c >= PICK_SLOT && !id) return 0; /* gone from the card since the page opened */
    if (sub == DISPLAY_CENTRE_RETURN) {
        if (centre_return_set(id ? SHORTCUT_APP : c, id)) navigator_back();
        return 0;
    }
    if (pinned) {
        if (!pinned_set(id ? PIN_APP : c, id)) return 0;
    } else if (!shortcut_set(id ? SHORTCUT_APP : c, id))
        return 0;
    coverflow_home_layout();
    if (pinned)
        pinned_text();
    else
        setting_text(SETTING_SHORTCUT);
    navigator_back();
    return 0;
}

static int shortcut_pick(void *ctx, event_t *event) { return pick(ctx, DISPLAY_SHORTCUT); }
static int pinned_pick(void *ctx, event_t *event) { return pick(ctx, DISPLAY_PINNED); }
static int gesture_pick(void *ctx, event_t *event) { return pick(ctx, DISPLAY_CENTRE_RETURN); }

void shortcut_rows(widget_t *view, int sub) {
    int pinned = sub == DISPLAY_PINNED;
    static const unsigned char fixed[] = {
        SHORTCUT_FAVOURITES, SHORTCUT_SHUFFLE,    SHORTCUT_RATED_ALBUMS, SHORTCUT_RATED_ARTISTS,
        SHORTCUT_PLAYLISTS,  SHORTCUT_ARTISTS,    SHORTCUT_ALBUMS,       SHORTCUT_GAMES,
        SHORTCUT_PODCASTS,   SHORTCUT_AUDIOBOOKS, SHORTCUT_SLEEP,        SHORTCUT_NONE
    };
    const char *chosen = pinned ? pinned_app() : shortcut_app();
    int s = pinned ? pinned_target() : shortcut(), slots[APPS_MAX];
    int (*press)(void *, event_t *) = pinned ? pinned_pick : shortcut_pick;
    if (sub == DISPLAY_CENTRE_RETURN) {
        press = gesture_pick;
        s = centre_return_rows(view, press, &chosen);
    }
    if (pinned) {
        for (int i = PIN_APPS; i <= PIN_NONE; ++i) pick_row(view, s == i, pinned_name(i), press, i);
    } else
        for (unsigned k = 0; k < sizeof fixed; ++k)
            pick_row(view, s == fixed[k], tr(shortcut_names[fixed[k]]), press, fixed[k]);
    for (int game = 0; game < 2; ++game)
        for (int k = 0, n = addon_sorted(game, slots); k < n; ++k) {
            const char *id = addon_slot_id(slots[k]);
            pick_row(view, s == (pinned ? PIN_APP : SHORTCUT_APP) && !strcmp(id, chosen),
                     addon_name_of(id), press, PICK_SLOT + slots[k]);
        }
}
