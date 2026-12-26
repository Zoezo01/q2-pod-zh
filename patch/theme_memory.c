/* The active appearance still uses the regular IPOD keys. Save it on the way
 * out, before selecting another theme that can share any of those keys. */
#include "navigation.h"

/* Stable field order, independent of the order in theme.xml. Each value is
 * two decimal digits, followed by the installed theme's palette index (two
 * more) and the six hex digits of an active Custom accent. */
static const unsigned char look_fields[] = { SETTING_ROUNDED,
                                             SETTING_HOME,
                                             SETTING_NPCENTRED,
                                             SETTING_ACCENT,
                                             SETTING_TIMETITLE,
                                             SETTING_OWN + OWN_SHOWQ2POD,
                                             SETTING_OWN + OWN_STATUSBAR,
                                             SETTING_OWN + OWN_HOMELIB,
                                             SETTING_OWN + OWN_ROWPREVIEW,
                                             SETTING_OWN + OWN_ROWART };
#define LOOK_CONFIG "/mnt/data/config.ini"

/* An installed theme is identified by its folder id and base, even while its
 * copy runs without the card. Built-ins use their persistent THEME number. */
static void look_key(char key[32], const theme_t *T, const char *id) {
    tk_snprintf(key, 32, "LOOK_%d_%s", (int)(T - themes), id ? id : "");
}

void theme_remember(void) {
    const theme_t *T = theme();
    char id[256] = "", key[32], text[2 * sizeof look_fields + 9];
    if (card_theme_on() == 2 && (!theme_id(id) || !valid_id(id))) return;
    look_key(key, T, id);
    for (unsigned i = 0; i < sizeof look_fields; ++i) {
        int s = look_fields[i], v = option_of(T, s) ? *option_slot(T, s) : 0;
        tk_snprintf(text + 2 * i, 3, "%02d", v);
    }
    unsigned rgb = *T->accent_slot == CUSTOM_ACCENT ? accent_input(T) : 0;
    tk_snprintf(text + 2 * sizeof look_fields, 9, "%02d%06x", card_theme_accent(), rgb);
    if (toolsWriteConfig(LOOK_CONFIG, "IPOD", key, text)) toast(tr("Could not save setting"));
}

int theme_recall(const theme_t *T, const char *id, theme_look *look) {
    char key[32], text[256] = "";
    look_key(key, T, id);
    toolsReadConfig(LOOK_CONFIG, "IPOD", key, text, "");
    if (strlen(text) != 2 * sizeof look_fields + 8) return 0;
    memset(look->value, -1, sizeof look->value);
    for (unsigned i = 0; i < sizeof look_fields; ++i) {
        int s = look_fields[i], v;
        const option_t *o = option_of(T, s);
        if (!o) continue;
        int count = s == SETTING_ACCENT ? T->n_schemes
                    : s < SETTING_OWN   ? setting_counts[s]
                                        : theme_keys[s - SETTING_OWN].n;
        if (!card_whole(text + 2 * i, 2, &v) || (unsigned)v >= (unsigned)count ||
            (o->values && ((unsigned)v >= 32 || !(o->values >> v & 1))))
            return 0;
        look->value[s] = v;
    }
    const char *tail = text + 2 * sizeof look_fields;
    if (!card_whole(tail, 2, &look->palette) || (unsigned)look->palette >= CT_ACCENTS) return 0;
    look->rgb = 0;
    for (int i = 2; i < 8; ++i) {
        int d = hex(tail[i]);
        if (d < 0) return 0;
        look->rgb = look->rgb * 16 + (unsigned)d;
    }
    return 1;
}
