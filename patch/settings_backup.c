/* Backup & Reset: take player preferences to another Q2. The card supplies bounded numbers and
 * theme ids. The firmware builds the keys. All other lines come from this player's config. */
#include "navigation.h"
#include "card_sync.h"

#define CONFIG "/mnt/data/config.ini"
#define BACKUP "/mnt/mmc/Q2 Pod Settings.q2"
#define CONFIG_MAX 32768
#define BACKUP_MAGIC 0x31533251 /* Q2S1 */

enum { PLAY, SYS, POD, IPOD, SECTIONS };
static const char *const headers[] = { "[PLAYSET]", "[SYSSET]", "[Q2POD]", "[IPOD]" };

typedef struct {
    const char *key;
    int section, count;
} option;

/* Numeric settings outside the Display and pod_rows tables. No volume, gain, output routing,
 * credentials, file paths, or settings that name an app or a device. */
static const option extra[] = {
    { "MEMORYPLAY", PLAY, 3 },
    { "GAPLESS", PLAY, 2 },
    { "JUMPFOLDER", PLAY, 2 },
    { "COVERMODE", PLAY, 2 },
    { "FOLDERCOVER", PLAY, 2 },
    { "ARTISTTYPE", PLAY, 2 },
    { "ALBUMTYPE", PLAY, 2 },
    { "KEYTONE", SYS, 2 },
    { "TIME24H", SYS, 2 },
    { "SCREENSAVER", SYS, 2 },
    { "SSAVERTIMESHOW", SYS, 2 },
    { "QSVOLUME", POD, 2 },
    { "WHEELSENSITIVITY", POD, 201 },
    { "RESUMEMIN", POD, 121 },
    { "XFADE", POD, 2 },
    { "XFADESEC", POD, 16 },
    { "MONO", POD, 4 },
    { "SWAPLR", POD, 2 },
    { "NIGHTSHIFT", POD, 3 },
    { "NIGHTK", POD, NS_COOL + 1 },
    { "NIGHTFROM", POD, 2360 },
    { "NIGHTUNTIL", POD, 2360 },
    { "LIGHTFROM", IPOD, 2360 },
    { "LIGHTUNTIL", IPOD, 2360 },
    { "MINIMAL_ACCENT", IPOD, ACCENT_N },
};

/* Power's warnings, output and connection policies, the Home shortcut and pinned app stay local. */
static const unsigned char portable[] = {
    POD_WAKE,          POD_ARTIST_CF,       POD_YEAR_OLD,       POD_LOCKCLOCK,
    POD_ARTIST_AZ,     POD_VOL_GUARD,       POD_HOLD_HOME,      POD_SMART_WIFI,
    POD_BIG_LIB,       POD_PL_CF,           POD_SCAN_DURATIONS, POD_CF_POSITION,
    POD_HIDE_STREAM,   POD_HIDE_FOLDER,     POD_REMIND_DAILY,   POD_HIDE_APPS,
    POD_HIDE_GAMES,    POD_HIDE_STORE,      POD_HIDE_HIRES,     POD_CF_ART_LOG,
    POD_CF_DUP_ALBUMS, POD_CF_DUP_SONGS,    POD_LOCKLAYOUT,     POD_LOCKGROUND,
    POD_LOCKSLIDER,    POD_LOCKRETURN,      POD_LOCKWHEEL,      POD_SAMPLERATE,
    POD_CROSSFEED,     POD_SPLIT_ARTISTS,   POD_SPLIT_GENRES,   POD_ALBUM_SKIP,
    POD_DISC_HEADS,    POD_HIDE_GENRES,     POD_HIDE_ERA,       POD_HIDE_RATINGS,
    POD_HIDE_ADDED,    POD_HIDE_RECENT,     POD_HIDE_PLAYED,    POD_HIDE_LONG,
    POD_HIDE_PODCASTS, POD_HIDE_AUDIOBOOKS, POD_HIDE_SCROBBLES, POD_ADDED_ALBUMS,
    POD_TIDAL_TITLE,   POD_NP_ANIM,
};
/* Keep the original channels, even when the selection needs a slightly different fill. */
static const char *const channels[][3] = {
    { "ACCENT_R", "ACCENT_G", "ACCENT_B" },
    { "MINIMAL_ACCENT_R", "MINIMAL_ACCENT_G", "MINIMAL_ACCENT_B" },
    { "CLASSIC_LIGHT_ACCENT_R", "CLASSIC_LIGHT_ACCENT_G", "CLASSIC_LIGHT_ACCENT_B" }
};
static const char *const *rgb_keys(const theme_t *T) {
    return channels[T->accent_slot == &st.accent           ? 0
                    : T->accent_slot == &st.minimal_accent ? 1
                                                           : 2];
}
int saved_rgb(const theme_t *T) {
    const char *const *keys = rgb_keys(T);
    int rgb = 0;
    for (int i = 0; i < 3; ++i) {
        int c = config_value("IPOD", keys[i], 256, -1);
        if (c < 0) return -1;
        rgb = rgb * 256 + c;
    }
    return rgb;
}

enum {
    EXTRA = sizeof extra / sizeof *extra,
    OLD_SLOTS = EXTRA + sizeof portable + SETTING_OWN - 1 + THEME_KEYS - 1,
    RGB_SLOTS = OLD_SLOTS + sizeof channels / sizeof **channels,
    FAV_SLOTS = RGB_SLOTS + 1,
    NIGHT_SLOTS = FAV_SLOTS + 1,
    MOTION_SLOTS = NIGHT_SLOTS + 1,
    CLASSIC_SLOTS = MOTION_SLOTS + 1,
    TITLE_SLOTS = CLASSIC_SLOTS + 1,
    KEYBOARD_SLOTS = TITLE_SLOTS + 3,
    KB_LAYOUT_SLOTS = KEYBOARD_SLOTS + 1,
    CHANNEL_SLOTS = KB_LAYOUT_SLOTS + 2,
    DSP_SLOTS = CHANNEL_SLOTS + 2,
    THEME_SLOTS = DSP_SLOTS + 3,
    ROOM_SLOTS = THEME_SLOTS + 2,
    SPATIAL_SLOTS = THEME_SLOTS + 3,
    FIELD_SLOTS = THEME_SLOTS + 4,
    STUDIO_SLOTS = THEME_SLOTS + ROOM_STUDIO + 1,
    CONTRAST_SLOTS = STUDIO_SLOTS + 1,
    CONTRAST_DEV_SLOTS = CONTRAST_SLOTS + 2,
    DIRECT_SLOTS = CONTRAST_DEV_SLOTS + 1,
    SLOTS = DIRECT_SLOTS + ROOM_LIMIT + 1 - ROOM_SPATIAL
};
/* Each table an export was made with: a new key goes at the end, as a layout of its own. */
enum {
    LAYOUT_OLD,
    LAYOUT_RGB,
    LAYOUT_FAV,
    LAYOUT_NIGHT,
    LAYOUT_MOTION,
    LAYOUT_CLASSIC,
    LAYOUT_TITLE,
    LAYOUT_KEYBOARD,
    LAYOUT_KB_LAYOUT,
    LAYOUT_CHANNELS,
    LAYOUT_DSP,
    LAYOUT_THEMES,
    LAYOUT_ROOMS,
    LAYOUT_SPATIAL,
    LAYOUT_FIELD,
    LAYOUT_STUDIO,
    LAYOUT_CONTRAST,
    LAYOUT_CONTRAST_DEV,
    LAYOUT_DIRECT,
    LAYOUT_BIAS,
    LAYOUTS
};
static const unsigned char layouts[LAYOUTS] = { [LAYOUT_OLD] = OLD_SLOTS,
                                                [LAYOUT_RGB] = RGB_SLOTS,
                                                [LAYOUT_FAV] = FAV_SLOTS,
                                                [LAYOUT_NIGHT] = NIGHT_SLOTS,
                                                [LAYOUT_MOTION] = MOTION_SLOTS,
                                                [LAYOUT_CLASSIC] = CLASSIC_SLOTS,
                                                [LAYOUT_TITLE] = TITLE_SLOTS,
                                                [LAYOUT_KEYBOARD] = KEYBOARD_SLOTS,
                                                [LAYOUT_KB_LAYOUT] = KB_LAYOUT_SLOTS,
                                                [LAYOUT_CHANNELS] = CHANNEL_SLOTS,
                                                [LAYOUT_DSP] = DSP_SLOTS,
                                                [LAYOUT_THEMES] = THEME_SLOTS,
                                                [LAYOUT_ROOMS] = ROOM_SLOTS,
                                                [LAYOUT_SPATIAL] = SPATIAL_SLOTS,
                                                [LAYOUT_FIELD] = FIELD_SLOTS,
                                                [LAYOUT_STUDIO] = STUDIO_SLOTS,
                                                [LAYOUT_CONTRAST] = CONTRAST_SLOTS,
                                                [LAYOUT_CONTRAST_DEV] = CONTRAST_DEV_SLOTS,
                                                [LAYOUT_DIRECT] = DIRECT_SLOTS,
                                                [LAYOUT_BIAS] = SLOTS };
/* Night Listening's reader ignores the final two bytes. Keep its checksum and put "rm" or
 * "RM" there so an older Q2 can still restore every setting it knows. */
enum { MOTION_OFF = 0x6d72, MOTION_ON = 0x4d52 };
/* One record for each explicit BLUR_<base>_<id>, including a zero mask overriding file defaults. */
typedef struct {
    unsigned char base, mask;
    char id[16];
} blur_choice;

/* A zero slot means the key was absent, otherwise the value plus one. Include the ordered key
 * names in the checksum so a build with a different table cannot apply a value to the wrong row. */
typedef struct {
    unsigned magic, checksum;
    unsigned short value[SLOTS];
    unsigned short themes;
    blur_choice blur[];
} backup;
_Static_assert(__builtin_offsetof(backup, blur) == 8 + 2 * (SLOTS + 1) && sizeof(blur_choice) == 18,
               "Q2S1 has no padding around theme choices");
/* Even the shortest entry takes ten bytes in config.ini. Keep this off the UI stack. */
#define BLUR_MAX (CONFIG_MAX / 10)
#define BACKUP_MAX (sizeof(backup) + BLUR_MAX * sizeof(blur_choice))

/* Every key in order, and the checksum of each layout's. */
static void options(option *keys, unsigned *sum) {
    memcpy(keys, extra, sizeof extra);
    int n = EXTRA;
    for (unsigned i = 0; i < sizeof portable; ++i) {
        int k = portable[i];
        keys[n++] = (option){ pod_key(k), POD, pod_choices(k) };
    }
    for (int i = 0; i < SETTING_OWN; ++i)
        if (i != SETTING_SHORTCUT) keys[n++] = (option){ setting_keys[i], IPOD, setting_counts[i] };
    /* ponytail: Show EQ stays on this player, as the shortcut does: a key here would move every
     * slot after it. To carry it, add it at the end as a layout of its own. */
    for (int i = 0; i < THEME_KEYS; ++i)
        if (i != OWN_SHOWEQ) keys[n++] = (option){ theme_keys[i].key, IPOD, theme_keys[i].n };
    for (unsigned i = 0; i < sizeof channels / sizeof *channels; ++i)
        for (int j = 0; j < 3; ++j) keys[n++] = (option){ channels[i][j], IPOD, 256 };
    /* CLASSIC_NP went into the backup between Reduce Motion and Show Both Ends. */
    for (int i = POD_HIDE_FAV; i <= POD_DYNAMICS; ++i) {
        if (i == POD_TITLE_ENDS) keys[n++] = (option){ CLASSIC_NP_KEY, IPOD, NP_CHOICES };
        keys[n++] = (option){ pod_key(i), POD, pod_choices(i) };
    }
    const unsigned char added[] = { POD_XFADE_SMOOTH, POD_ROOM, POD_CF_CARDS };
    for (unsigned i = 0; i < sizeof added; ++i)
        keys[n++] = (option){ pod_key(added[i]), POD, pod_choices(added[i]) };
    for (int i = 0; i <= ROOM_STUDIO; ++i) {
        /* Retired rooms never had Dynamics Auto. */
        int count = i < ROOM_SPATIAL ? WIDTH_STEPS * 2 * DYNAMICS_AUTO : ROOM_MIX_COUNT;
        keys[n++] = (option){ room_mix_keys[i], POD, count };
    }
    keys[n++] = (option){ pod_key(POD_CONTRAST), POD, SPECTRAL_MODES };
    /* Two retired slots in development backups. Verify their checksum and
     * range on import, but never read or write these keys in config.ini. */
    keys[n++] = (option){ "DSEPHASE", POD, 4 };
    keys[n++] = (option){ "DSEDEPTH", POD, 21 };
    keys[n++] = (option){ room_mix_keys[ROOM_DIRECT], POD, ROOM_MIX_COUNT };
    for (int i = ROOM_SPATIAL; i <= ROOM_LIMIT; ++i)
        keys[n++] = (option){ width_bias_keys[i], POD, BIAS_STEPS };
    unsigned h = FNV_SEED;
    for (int i = 0; i < n; ++i) {
        h = fnv(h, (const unsigned char *)headers[keys[i].section]);
        h = fnv(h, (const unsigned char *)keys[i].key);
        for (int l = 0; l < LAYOUTS; ++l)
            if (i + 1 == layouts[l]) sum[l] = h;
    }
    keys[CONTRAST_SLOTS].section = keys[CONTRAST_SLOTS + 1].section = SECTIONS;
}

static int valid(const option *k, int v) {
    if (v < 0 || v >= k->count) return 0;
    if (k->count == 2360) return v % 100 < 60;
    if (!strcmp(k->key, "NIGHTK")) return v >= NS_WARM && !(v % NS_STEP);
    if (!strcmp(k->key, "WHEELSENSITIVITY")) return v >= WHEEL_PCT_MIN && !(v % 10);
    if (!strcmp(k->key, "RESUMEMIN")) return !v || (v >= 20 && !(v % 5));
    if (!strcmp(k->key, "XFADESEC")) return v > 0;
    return 1;
}

/* A built-in has no id. Card themes use exactly the ids accepted at boot. */
static int blur_key(const char *line, unsigned len, blur_choice *c) {
    if (len < 7 || len > 22 || strncasecmp(line, "BLUR_", 5) || line[6] != '_') return 0;
    c->base = line[5] - '0';
    for (unsigned i = 0; i < len - 7; ++i) {
        char ch = line[7 + i];
        c->id[i] = ch >= 'A' && ch <= 'Z' ? ch + 'a' - 'A' : ch;
    }
    return c->base < THEME_N && (!c->id[0] || valid_id(c->id));
}

static int has_blur(const backup *b, unsigned n, const blur_choice *c) {
    for (unsigned i = 0; i < n; ++i)
        if (b->blur[i].base == c->base && !strcmp(b->blur[i].id, c->id)) return 1;
    return 0;
}

/* Write the restored keys just under their header, skipping their old lines. An absent key
 * returns to its default. A section this player hasn't used yet is added only if needed. */
static int section_write(char *out, int at, int section, const option *keys, const backup *b) {
    int header = 0;
    for (unsigned i = 0, j = 0; keys[i].key || (section == POD && j < b->themes);) {
        const char *key = keys[i].key;
        char name[32];
        unsigned value;
        if (key) {
            value = b->value[i];
            if (keys[i++].section != section || !value) continue;
            --value;
        } else {
            const blur_choice *c = &b->blur[j++];
            snprintf(name, sizeof name, "BLUR_%u_%s", c->base, c->id);
            key = name;
            value = c->mask;
        }
        int n = snprintf(out + at, CONFIG_MAX - at, "%s%s%s=%u\n", header ? "" : headers[section],
                         header ? "" : "\n", key, value);
        if (n < 0 || n >= CONFIG_MAX - at) return -1;
        at += n;
        header = 1;
    }
    return at;
}

/* toolsReadConfig trims both sides and ignores case. A second spelling of [IPOD]
 * left ahead of the restored one would keep this player's old choices at boot. */
static int blank(char c) { return c == ' ' || c == '\t' || c == '\r'; }
static int section_of(const char *line) {
    const char *end = line + strlen(line);
    while (end > line && blank(end[-1])) --end;
    if (end == line || end[-1] != ']') return -1;
    ++line;
    --end;
    while (line < end && blank(*line)) ++line;
    while (end > line && blank(end[-1])) --end;
    unsigned len = (unsigned)(end - line);
    for (int i = 0; i < SECTIONS; ++i)
        if (strlen(headers[i]) == len + 2 && !strncasecmp(line, headers[i] + 1, len)) return i;
    return -1;
}

/* Index of a portable key on this config line. Everything else belongs to this Q2. */
enum { THEME_CHOICE = -2 };
static int lookup(const option *keys, int section, const char *line, const char **value,
                  blur_choice *c) {
    const char *eq = strstr(line, "=");
    if (!eq) return -1;
    *value = eq + 1;
    while (eq > line && blank(eq[-1])) --eq;
    unsigned len = (unsigned)(eq - line);
    for (int i = 0; keys[i].key; ++i)
        if (keys[i].section == section && strlen(keys[i].key) == len &&
            !strncasecmp(line, keys[i].key, len))
            return i;
    return section == POD && blur_key(line, len, c) ? THEME_CHOICE : -1;
}

static int option_number(const char *value) {
    while (blank(*value)) ++value;
    if (!*value) return -1;
    int v = 0;
    for (; *value && !blank(*value); ++value) {
        if (*value < '0' || *value > '9' || v >= 1000) return -1;
        v = v * 10 + *value - '0';
    }
    while (blank(*value)) ++value;
    return *value ? -1 : v;
}

static int transfer(config_reader *r, const option *keys, backup *b, char *out) {
    int section = -1, seen = 0, at = 0, got;
    while ((got = config_line(r)) > 0) {
        char *line = r->line;
        if (got != 1 && r->end) return -1; /* a line past stock's limit */
        if (line[0] == '[') {
            section = section_of(line);
            if (section >= 0) {
                if (seen & (1 << section)) return -1;
                seen |= 1 << section;
                if (out) {
                    int start = at;
                    at = section_write(out, at, section, keys, b);
                    if (at < 0) return -1;
                    if (at > start) continue;
                }
            }
        } else {
            const char *value;
            blur_choice c = { 0 };
            int i = lookup(keys, section, line, &value, &c);
            if (i >= 0) {
                if (out) continue;
                int v = option_number(value);
                if (b->value[i] || !valid(&keys[i], v)) return -1;
                b->value[i] = (unsigned short)(v + 1);
            } else if (i == THEME_CHOICE) {
                /* Keep this player's choices for themes the backup doesn't mention. */
                if (has_blur(b, b->themes, &c)) {
                    if (out) continue;
                    return -1;
                }
                if (!out) {
                    int v = option_number(value);
                    if (v < 0 || v > 15 || b->themes == BLUR_MAX) return -1;
                    c.mask = (unsigned char)v;
                    b->blur[b->themes++] = c;
                }
            }
        }
        if (out) {
            int n = snprintf(out + at, CONFIG_MAX - at, "%s\n", line);
            if (n < 0 || n >= CONFIG_MAX - at) return -1;
            at += n;
        }
    }
    if (got < 0 || !(seen & (1 << PLAY)) || !(seen & (1 << SYS))) return -1;
    for (int i = 0; out && i < SECTIONS; ++i)
        if (!(seen & (1 << i)) && (at = section_write(out, at, i, keys, b)) < 0) return -1;
    return at;
}

/* Hold the settings writer's lock across the one read and (for import) the one replacement.
 * Never hold it across a dialog or reboot, which can each save settings of their own. */
static int config_transfer(const option *keys, backup *b, int restore) {
    char *out = restore ? calloc(1, CONFIG_MAX) : 0;
    if (restore && !out) return 0;
    pthread_mutex_lock(config_mutex);
    config_reader r = { .f = fopen(CONFIG, "rb"), .strict = 1 };
    int n = r.f ? transfer(&r, keys, b, out) : -1;
    if (r.f && fclose(r.f)) n = -1;
    int ok = n >= 0;
    if (restore && ok) {
        ok = n && blob_io(CONFIG, CONFIG ".new", out, n, 1);
        if (ok) sync_directory("/mnt/data");
    }
    pthread_mutex_unlock(config_mutex);
    free(out);
    return ok;
}

/* One replacement under the settings lock. A failed write cannot change even one channel
 * of a previously active Custom, or leave the preset without the retired colour it replaced. */
int save_accent(const theme_t *T, int value, unsigned rgb) {
    const char *const *names = rgb_keys(T);
    option keys[5] = { { T->accent_key, IPOD, ACCENT_N } };
    backup b = { .value = { (unsigned short)(value + 1) } };
    for (int i = 0; i < 3; ++i) {
        keys[i + 1] = (option){ names[i], IPOD, 256 };
        b.value[i + 1] = (unsigned short)((rgb >> (16 - 8 * i) & 255) + 1);
    }
    return config_transfer(keys, &b, 1);
}

/* The theme count follows the last fixed slot, including for the earlier 113 and 115.
 * Both the count and the records are covered. Older layouts exclude their padding. */
static unsigned data_bytes(const backup *b, unsigned slots) {
    if (slots < THEME_SLOTS) return slots * 2;
    unsigned count = slots < SLOTS ? b->value[slots] : b->themes;
    return slots * 2 + 2 + count * sizeof *b->blur;
}
static unsigned backup_bytes(const backup *b, unsigned slots) {
    unsigned size = data_bytes(b, slots);
    return 8 + (slots >= THEME_SLOTS ? size : (size + 3) & ~3u);
}
static unsigned backup_sum(const backup *b, unsigned slots, unsigned seed) {
    return hash_bytes(seed, (const unsigned char *)b + 8, data_bytes(b, slots));
}

static int load_backup(backup *b, const option *keys, const unsigned *sum) {
    if (file_mode(BACKUP) != 0100000) return 0;
    void *f = fopen(BACKUP, "rb");
    if (!f) return 0;
    char extra_byte;
    unsigned bytes = fread(b, 1, BACKUP_MAX, f);
    int ok = !fread(&extra_byte, 1, 1, f) && !ferror(f);
    if (fclose(f) || !ok || b->magic != BACKUP_MAGIC) return 0;
    /* Q2S1 pads to four bytes. HIDEFAV occupies the RGB layout's padding,
     * so only the checksum distinguishes those two. Ignore any old padding. */
    int n = 0;
    for (int l = 0; l < LAYOUTS; ++l) {
        if (bytes == backup_bytes(b, layouts[l]) &&
            b->checksum == backup_sum(b, layouts[l], sum[l]))
            n = layouts[l];
    }
    if (!n) return 0;
    if (n >= THEME_SLOTS && n < SLOTS) {
        unsigned rooms = n >= ROOM_SLOTS ? n - THEME_SLOTS : 2;
        if (rooms > ROOM_STUDIO + 1) rooms = ROOM_STUDIO + 1;
        if (b->value[n] > BLUR_MAX || (n < DIRECT_SLOTS && b->value[DSP_SLOTS + 1] > rooms))
            return 0;
        memmove(&b->themes, b->value + n, bytes - 8 - 2 * n);
    }
    if (b->themes > BLUR_MAX) return 0;
    for (unsigned i = 0; i < b->themes; ++i) {
        const blur_choice *c = &b->blur[i];
        if (c->base >= THEME_N || c->mask > 15 || c->id[sizeof c->id - 1] ||
            (c->id[0] && !valid_id(c->id)) || has_blur(b, i, c))
            return 0;
        for (unsigned j = strlen(c->id) + 1; j < sizeof c->id; ++j)
            if (c->id[j]) return 0;
    }
    int old = n == OLD_SLOTS;
    if (n == NIGHT_SLOTS) {
        unsigned tag = b->value[n];
        if (tag == MOTION_OFF || tag == MOTION_ON) b->value[n++] = tag == MOTION_ON ? 2 : 1;
    }
    if (n < SLOTS) memset(b->value + n, 0, sizeof b->value - n * sizeof *b->value);
    for (int i = 0; i < n; ++i)
        if (b->value[i] && (!valid(&keys[i], b->value[i] - 1) ||
                            (old && keys[i].count == ACCENT_N && b->value[i] > 12)))
            return 0;
    return 1;
}

/* Compare the exact export, including any Reduce Motion tag in an older layout's padding.
 * One extra byte detects a longer file. Close the reader before replacing the last backup. */
static int save_backup(backup *b, unsigned bytes) {
    const char *tmp = BACKUP ".tmp";
    if (!blob_io(tmp, tmp, b, bytes, 1)) return 0;
    void *f = fopen(tmp, "rb");
    if (!f) return 0;
    unsigned char copy[512];
    unsigned at = 0;
    while (at < bytes) {
        unsigned n = bytes - at < sizeof copy ? bytes - at : sizeof copy;
        if (fread(copy, 1, n, f) != n || memcmp(copy, (unsigned char *)b + at, n)) break;
        at += n;
    }
    int ok = at == bytes && !fread(copy, 1, 1, f) && !ferror(f);
    return !fclose(f) && ok && !rename(tmp, BACKUP);
}

static void settings_file(backup *b, int restore) {
    option keys[SLOTS + 1] = { 0 };
    unsigned sum[LAYOUTS];
    options(keys, sum);
    b->magic = BACKUP_MAGIC;
    if (restore) {
        if (shelf_hold_restart()) return;
        if (!load_backup(b, keys, sum)) {
            toast(tr("No valid settings backup"));
            return;
        }
        if (confirm_over(tr("Import settings and restart?"), tr("Import"), 0) != 10) return;
        if (g_usblink_status != 2 && card_mounted() && config_transfer(keys, b, 1))
            ringnav_reboot();
        else
            toast(tr("Could not import settings"));
    } else {
        int missing = access(BACKUP, 0);
        int ok = (!missing || *__errno_location() == 2 /* ENOENT */) && config_transfer(keys, b, 0);
        /* Keep the oldest compatible export unless a non-default setting needs a newer slot. */
        int layout = b->value[CLASSIC_SLOTS] > 1  ? LAYOUT_TITLE
                     : b->value[MOTION_SLOTS] > 1 ? LAYOUT_CLASSIC
                                                  : LAYOUT_NIGHT;
        for (int i = TITLE_SLOTS; i < KEYBOARD_SLOTS; ++i)
            if (b->value[i] > 1) layout = LAYOUT_KEYBOARD;
        /* An explicit Off also overrides a Russian switch from an older build. */
        if (b->value[KEYBOARD_SLOTS]) layout = LAYOUT_KB_LAYOUT;
        if ((b->value[KB_LAYOUT_SLOTS] && b->value[KB_LAYOUT_SLOTS] != WIDTH_NORMAL + 1) ||
            b->value[KB_LAYOUT_SLOTS + 1] > 1)
            layout = LAYOUT_CHANNELS;
        if (b->value[CHANNEL_SLOTS] > 1 || b->value[CHANNEL_SLOTS + 1] > 1) layout = LAYOUT_DSP;
        /* Older exports omitted room ID 1. Both that ID and a missing key select Studio. */
        if (b->value[DSP_SLOTS] > 1 || b->value[DSP_SLOTS + 1] == 1 ||
            b->value[DSP_SLOTS + 2] == 1 || b->themes)
            layout = LAYOUT_THEMES;
        for (int i = THEME_SLOTS; i < ROOM_SLOTS; ++i)
            if (b->value[i]) layout = LAYOUT_ROOMS;
        /* Slot 2 predates Spatial. Preserve its key and layout for round trips. */
        if (b->value[DSP_SLOTS + 1] == 3 || b->value[THEME_SLOTS + 2]) layout = LAYOUT_SPATIAL;
        if (b->value[DSP_SLOTS + 1] == ROOM_SPATIAL + 1 || b->value[THEME_SLOTS + ROOM_SPATIAL])
            layout = LAYOUT_FIELD;
        if (b->value[DSP_SLOTS + 1] == ROOM_STUDIO + 1 || b->value[THEME_SLOTS + ROOM_STUDIO])
            layout = LAYOUT_STUDIO;
        if (b->value[STUDIO_SLOTS]) layout = LAYOUT_CONTRAST;
        if (b->value[DSP_SLOTS + 1] > ROOM_STUDIO + 1 || b->value[CONTRAST_DEV_SLOTS])
            layout = LAYOUT_DIRECT;
        for (int i = DIRECT_SLOTS; i < SLOTS; ++i)
            if (b->value[i] > 1) layout = LAYOUT_BIAS;
        if (ok && !missing) {
            int glass = 0; /* Older firmware accepts only the first three styles. */
            for (unsigned i = 0; i < sizeof portable; ++i)
                if (portable[i] == POD_LOCKSLIDER) glass = b->value[EXTRA + i] == GLANCE_GLASS + 1;
            const char *ask = layout >= LAYOUT_TITLE || glass
                                  ? tr("Replace backup?\nOlder versions can't import it.")
                                  : tr("Replace the settings backup?");
            if (confirm_over(ask, tr("Replace"), 0) != 10) return;
        }
        unsigned slots = layouts[layout];
        if (slots >= THEME_SLOTS && slots < SLOTS)
            memmove(b->value + slots, &b->themes, 2 + b->themes * sizeof *b->blur);
        unsigned bytes = backup_bytes(b, slots);
        b->checksum = backup_sum(b, slots, sum[layout]);
        if (slots == NIGHT_SLOTS && b->value[NIGHT_SLOTS])
            b->value[NIGHT_SLOTS] = b->value[NIGHT_SLOTS] == 2 ? MOTION_ON : MOTION_OFF;
        if (ok && card_mounted() && g_usblink_status != 2) {
            if (save_backup(b, bytes)) {
                int synced = sync_file(BACKUP);
                sync_directory("/mnt/mmc");
                toast(synced ? tr("Settings saved to SD card") : tr("Could not export settings"));
                return;
            }
            unlink(BACKUP ".tmp");
        }
        toast(tr("Could not export settings"));
    }
}

int settings_transfer(void *ctx, event_t *event) {
    if (g_usblink_status == 2 || !card_mounted()) {
        toast(tr("SD card unavailable"));
        return 0;
    }
    backup *b = calloc(1, BACKUP_MAX);
    if (b) {
        settings_file(b, ctx != 0);
        free(b);
    } else
        toast(ctx ? tr("Could not import settings") : tr("Could not export settings"));
    return 0;
}
