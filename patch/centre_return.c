/* Controls → Shortcut Gesture (Centre + Return). Share Shortcut's targets, including card
 * apps by id. Only this picker offers the settings pages and sound controls. */
#include "navigation.h"

/* CENTRERETURN stores these numbers. Append new choices. */
enum {
    QUICK = SETTING_N_SHORTCUT,
    SYSTEM,
    PLAYBACK,
    PRESETS,
    CROSSFEED,
    SURROUND,
    WIDTH_MODE,
    DYNAMICS,
    SOUND_PANEL,
    TARGETS
};
static const char *const actions[] = { N_("Quick Settings"),     N_("System Settings"),
                                       N_("Playback Settings"),  N_("EQ Presets"),
                                       N_("Cycle Crossfeed"),    N_("Toggle Surround"),
                                       N_("Toggle Smart Width"), N_("Cycle Dynamics") };
static char app[16] __attribute__((section(".scratch")));

int centre_return_target(void) {
    int s = config_value("Q2POD", "CENTRERETURN", TARGETS, SHORTCUT_NONE);
    if (s == SHORTCUT_APP) {
        char id[256] = "";
        toolsReadConfig("/mnt/data/config.ini", "Q2POD", "CENTRERETURN_APP", id, "");
        if (!valid_id(id)) return SHORTCUT_NONE;
        tk_snprintf(app, sizeof app, "%s", id);
    } else if (s < QUICK && !shortcut_names[s])
        return SHORTCUT_NONE;
    return s;
}

int centre_return_rows(widget_t *view, int (*press)(void *, event_t *), const char **chosen) {
    int s = centre_return_target();
    for (int i = QUICK; i < SOUND_PANEL; ++i) {
        /* First among the sound shortcuts, last in config.ini so the IDs stay put. */
        if (i == PRESETS) pick_row(view, s == SOUND_PANEL, tr("DSP Panel"), press, SOUND_PANEL);
        pick_row(view, s == i, tr(actions[i - QUICK]), press, i);
    }
    *chosen = app;
    return s;
}
int centre_return_set(int target, const char *id) {
    if ((id && toolsWriteConfig("/mnt/data/config.ini", "Q2POD", "CENTRERETURN_APP", id)) ||
        write_int_config(target, "Q2POD", "CENTRERETURN")) {
        toast(tr("Could not save setting"));
        return 0;
    }
    return 1;
}

void centre_return_open(widget_t *top, int target) {
    const char *page = widget_get_prop_str(top, "name", "");
    if (!tk_strcmp(page, "statusbar_dialog"))
        dialog_quit(top, 0);
    else if (target == QUICK)
        quick_pull();
    else if (target == SYSTEM) {
        if (tk_strcmp(page, "sysset_page")) navigator_to("systemset/sysset_page");
    } else if (target == PLAYBACK) {
        if (tk_strcmp(page, "playset_page")) navigator_to("playset/playset_page");
    } else if (target == SOUND_PANEL)
        sound_panel_open(top);
    else if (target == PRESETS)
        peq_presets(top);
    else if (target >= CROSSFEED && target < SOUND_PANEL) {
        static const unsigned char channel[] = { POD_CROSSFEED, POD_SURROUND, POD_WIDTH_MODE,
                                                 POD_DYNAMICS };
        channel_shortcut(top, channel[target - CROSSFEED]);
    } else {
        /* These pages keep their class in one static word each. A second copy changes it, and the
         * first, back on top, acts on the second's list under its own rows. So an open copy
         * closes. */
        static const char *const own[] = { 0, "localclass_page", "album_page", "allmusic_page" };
        widget_t *wm = window_manager(),
                 *old = target > 0 && target < 4 ? widget_lookup(wm, own[target], 0) : 0;
        if (old) window_manager_close_window_force(wm, old);
        shortcut_open(target, app, 0, 0);
    }
}
