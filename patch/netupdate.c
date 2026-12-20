/* Network Update (docs/internals.md#network-update): System Update's second row fetches the latest
 * Q2 Pod release from GitHub to the card's update.tar, then hands over to stock's TF card update.
 */
#include "peq.h"

/* The tag in a releases/latest redirect, ".../releases/tag/1.3.4": what follows the last '/'. */
const char *netupdate_tag(const char *location) {
    const char *slash = location ? strrchr(location, '/') : 0;
    return slash && strstr(location, "/releases/tag/") && slash[1] ? slash + 1 : 0;
}

/* Q2 Shelf (docs/internals.md#q2-shelf): the apps in sources.list (fetched from q2-pod's repo,
 * cached on the card) from their GitHub releases' zips, unpacked by unzip into the card's staging
 * folder, then moved into place file by file. */
#ifdef PEQ_HOST
#include <sys/stat.h>
/* Info-ZIP's takes the same options; quiet, as it warns of -x patterns nothing matched. */
#define UNZIP "unzip 2>/dev/null"
#else
#define UNZIP "busybox unzip" /* lists as stock's 1.31.1 did (docs/third-party.md#busybox) */
#endif
#define CARD PEQ_ROOT "/mnt/mmc"
#define SH_DIR CARD "/.q2"
#define STAGING SH_DIR "/staging"
#define SH_CAP (1u << 30) /* the most an install may unpack */
/* The list and the card have independent limits. Each slot takes 224 bytes in shelf_apps and
 * again in sh.next. The list's test checks that every published line fits. */
#define SH_LIST_MAX 96
#define SH_CUSTOM_MAX 16
#define SH_MAX (SH_LIST_MAX + SH_CUSTOM_MAX)

enum { SH_OK, SH_NET, SH_SPACE, SH_CARD, SH_MISSING, SH_BAD, SH_CANCELLED, SH_BUSY };
/* repo: its GitHub owner/name; id: the repo's name less "q2-", for the card folder .<id>, the tag
 * and file list; keep: unzip -x patterns an update never writes (the user's); bin: the app's
 * binary, present without a tag file meaning a manual install, and moved after every other file:
 * a card app is there once its binary is. dropped: gone from the list but installed, so it can only
 * be removed. game: listed under [Games], so on the App Store's Games tab. lang: listed under
 * [Languages], the language pack Setup's More Languages… installs. */
typedef struct {
    char name[32], id[16], repo[80], dir[17], bin[40], latest[32], dropped, game, lang;
    const char *keep;
} shelf_app;
extern shelf_app shelf_apps[SH_MAX]; /* global: test/fw reads both by name */
extern int shelf_n;
shelf_app shelf_apps[SH_MAX];
int shelf_n;
#define apps shelf_apps
/* The App Store's Themes tab: themes.list's themes (shelf_themes_read), theme t's row TH_ROW + t,
 * past the apps' and the page's own two (ROW_CHECK, ROW_ALL). */
#define TH_MAX 32 /* themes.list's most (its FORMAT.md) */
#define TH_ROW (SH_MAX + 2)
_Static_assert(TH_MAX <= SH_MAX, "sh.map and sh.row hold a tab of themes");
#define TH_UNPACK_MAX (1u << 20) /* TH_FILES of FORMAT.md's files come to 868,352 bytes at most */
#define TH_FILES 8 /* FORMAT.md's most files; its tools/pack.py writes no folder entry */
typedef struct {
    char id[16], version[8], name[28];
} shelf_theme;
extern shelf_theme shelf_themes[TH_MAX]; /* global, as shelf_apps */
extern int shelf_tn;
shelf_theme shelf_themes[TH_MAX];
int shelf_tn;

/* Row i's id: app i's, or theme row i's. */
static const char *sh_id(int i) { return i >= TH_ROW ? shelf_themes[i - TH_ROW].id : apps[i].id; }

/* Q2 Pod's own, whose folders, binaries and kept files differ from a card app's (addon.c: .<id>,
 * .<id>/q2-<id>, nothing kept); matched by the repo's name, so a fork is the same app. */
static const struct {
    const char *repo, *id, *dir, *keep, *bin;
} special[] = {
    { "q2-rockbox", "rockbox", ".rockbox", ".rockbox/config.cfg", ".rockbox/rockbox" },
    { "q2-rockbox-themes", "themes", ".rockbox", ".rockbox/config.cfg", "" },
};
static const char *const reserved[] = { CARD_RESERVED };

/* Whether id is a special[] app's, which a remove never deletes whole. */
static int special_id(const char *id) {
    for (unsigned k = 0; k < sizeof special / sizeof *special; ++k)
        if (!strcmp(special[k].id, id)) return 1;
    return 0;
}

/* Whether s's n bytes are all a-z0-9- (kind 0, an id), or A-Z too (1, an owner), or ._ too (2). */
static int only(const char *s, unsigned n, int kind) {
    for (unsigned i = 0; i < n; ++i) {
        char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' ||
              (kind && c >= 'A' && c <= 'Z') || (kind > 1 && (c == '.' || c == '_'))))
            return 0;
    }
    return n > 0;
}

/* sources.list's lines, "owner/repo [Name]" ("#" a comment, "-" before it a dropped app), into
 * out after its n entries, max in all, each owner, repo and id checked (they go into URLs and shell
 * commands; the id as addon.c's, 1 to 15 of a-z0-9-), a bad or repeated id's line skipped. A line
 * "[Games]" makes the apps after it games, "[Languages]" marks them lang, any other "[...]" line
 * apps again; firmware before the tabs skips both, as a bad owner. The count. */
static int append_sources(const char *text, shelf_app *out, int n, int max) {
    int game = 0, lang = 0;
    for (const char *p = text, *e; p && *p && n < max; p = *e ? e + 1 : e) {
        e = strstr(p, "\n") ?: p + strlen(p);
        while (p < e && (*p == ' ' || *p == '\t')) ++p;
        if (p < e && *p == '[') {
            game = e - p >= 7 && !memcmp(p, "[Games]", 7);
            lang = e - p >= 11 && !memcmp(p, "[Languages]", 11);
            continue;
        }
        int dropped = p < e && *p == '-';
        p += dropped;
        const char *end = e, *slash = p, *sp = p;
        while (end > p && (unsigned char)end[-1] <= ' ') --end; /* "\r" too */
        while (sp < end && *sp != ' ' && *sp != '\t') ++sp;
        while (slash < sp && *slash != '/') ++slash;
        const char *repo = slash + 1, *name = sp;
        while (name < end && (*name == ' ' || *name == '\t')) ++name;
        unsigned owner = slash - p, rn = sp < repo ? 0 : sp - repo, nn = end - name;
        if (p == end || *p == '#') continue;
        if (owner > 39 || !only(p, owner, 1) || !only(repo, rn, 2) ||
            owner + 1 + rn >= sizeof out->repo || nn >= sizeof out->name)
            continue;
        int bad = 0;
        for (const char *c = name; c < end; ++c) bad |= (unsigned char)*c < ' ' || *c == 127;
        shelf_app a = { .dropped = (char)dropped, .game = (char)game, .lang = (char)lang };
        memcpy(a.repo, p, owner + 1 + rn);
        snprintf(a.name, sizeof a.name, "%.*s", (int)(nn ? nn : rn), nn ? name : repo);
        const char *id = rn > 3 && !memcmp(repo, "q2-", 3) ? repo + 3 : repo;
        unsigned in = repo + rn - id;
        for (unsigned k = 0; k < sizeof special / sizeof *special; ++k) {
            if (strlen(special[k].repo) == rn && !memcmp(special[k].repo, repo, rn)) {
                snprintf(a.id, sizeof a.id, "%s", special[k].id);
                snprintf(a.dir, sizeof a.dir, "%s", special[k].dir);
                snprintf(a.bin, sizeof a.bin, "%s", special[k].bin);
                a.keep = special[k].keep;
            } else if (strlen(special[k].id) == in && !memcmp(special[k].id, id, in))
                bad = 1; /* another repo's "rockbox" is not Q2 Pod's */
        }
        if (!*a.id) {
            if (in > 15 || !only(id, in, 0)) continue;
            for (unsigned k = 0; k < sizeof reserved / sizeof *reserved; ++k)
                bad |= strlen(reserved[k]) == in && !memcmp(reserved[k], id, in);
            memcpy(a.id, id, in);
            snprintf(a.dir, sizeof a.dir, ".%s", a.id);
            snprintf(a.bin, sizeof a.bin, ".%s/q2-%s", a.id, a.id);
            a.keep = "";
        }
        for (int k = 0; k < n; ++k) bad |= !strcmp(out[k].id, a.id);
        if (!bad) out[n++] = a;
    }
    return n;
}

int shelf_sources(const char *text, shelf_app *out, int max) {
    return append_sources(text, out, 0, max);
}

/* GitHub's release JSON is read by hand, not with demo's cJSON (a pre-1.0 one: recursive, keys
 * matched without case, the whole reply parsed or none of it): only these keys are read, nothing is
 * allocated, and nothing else in a reply can fail them. */
/* The value after key in json, past its colon; 0 if none. */
static const char *json_at(const char *json, const char *key) {
    const char *p = json ? strstr(json, key) : 0;
    if (!p) return 0;
    for (p += strlen(key); *p == ' ' || *p == ':'; ++p) {}
    return p;
}

/* The JSON string at p into out: none with escapes, which GitHub's tags, names and URLs lack. */
static int json_string(const char *p, char *out, unsigned n) {
    unsigned i = 0;
    if (!p || *p++ != '"') return 0;
    for (; p[i] && p[i] != '"' && p[i] != '\\' && i + 1 < n; ++i) out[i] = p[i];
    out[i] = 0;
    return i && p[i] == '"';
}

/* The asset whose name is at p: its SHA-256 as 64 hex digits in sha (65 bytes), from its own
 * "digest": "sha256:…", GitHub's record of the bytes uploaded. 0 when it has none before its last
 * key, so never the next asset's (uploads before June 2025 have none). */
static int asset_sha(const char *p, char *sha) {
    char s[128];
    const char *end = strstr(p, "\"browser_download_url\""), *d = json_at(p, "\"digest\"");
    if (!end || !d || d > end || !json_string(d, s, sizeof s)) return 0;
    /* NOLINTNEXTLINE(clang-analyzer-unix.cstring.UninitializedRead): strlen(s) is 71 */
    if (strlen(s) != 71 || memcmp(s, "sha256:", 7)) return 0;
    for (int i = 7; i < 71; ++i)
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return 0;
    memcpy(sha, s + 7, 65);
    return 1;
}

/* GitHub's releases/latest JSON: the tag, and the first asset whose name ends in .zip, its URL,
 * size and SHA-256 (asset_sha's, sha "" for a zip GitHub gives none). 0 when another is missing. */
int shelf_release(const char *json, char *tag, unsigned tn, char *url, unsigned un, unsigned *size,
                  char *sha) {
    char name[128];
    if (!json_string(json_at(json, "\"tag_name\""), tag, tn)) return 0;
    for (const char *p = json_at(json, "\"assets\""); (p = json_at(p, "\"name\""));) {
        unsigned n = json_string(p, name, sizeof name) ? strlen(name) : 0;
        if (n > 4 && !strcmp(name + n - 4, ".zip")) {
            const char *s = json_at(p, "\"size\"");
            *size = s ? (unsigned)atoi(s) : 0;
            if (!asset_sha(p, sha)) *sha = 0;
            return *size && json_string(json_at(p, "\"browser_download_url\""), url, un);
        }
    }
    return 0;
}

/* ---- 中文版：中文语言包（.pod-zh，在 sources.list 的 [Languages] 下，repo Zoezo01/q2-pod-zh）的
 * 版本校对 ----
 * 语言包和固件发布在同一个 Release 里，Release 的 tag 每发一个固件就变。照 upstream 原样拿 tag 与
 * .tag 比，每次固件更新之后商店都会给语言包标「更新」。语言包改用自己的版本号：它的 zip 资产名叫
 * langs-zh-<版本>.zip（tools/langpack_zh.py 的 LANGPACK_VERSION，改译文或字体才 +1），安装后 .tag
 * 记 <版本>，检查更新也从最新 Release 的资产名里取 <版本> 来比。固件 tag 怎么变都不影响，只有资产名
 * 里的版本变了才提示更新。前两个函数给 test/fw/test_netupdate.py 调。 */
#define LANGPACK_ID "pod-zh"
static int langpack(const shelf_app *a) { return !strcmp(a->id, LANGPACK_ID); }

/* The version in a pack asset's name "langs-zh-<v>.zip" (v: digits, a-z, '.' and '-'), into out; 0
 * when the name isn't the pack's or the version doesn't fit. */
int langpack_ver(const char *asset, char *out, unsigned n) {
    static const char pre[] = "langs-zh-";
    if (!asset || strncmp(asset, pre, sizeof pre - 1)) return 0;
    const char *v = asset + sizeof pre - 1, *e = strstr(v, ".zip");
    if (!e || strcmp(e, ".zip") || e == v || (unsigned)(e - v) >= n) return 0;
    for (const char *c = v; c < e; ++c)
        if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'z') || *c == '.' || *c == '-'))
            return 0;
    memcpy(out, v, (unsigned)(e - v));
    out[e - v] = 0;
    return 1;
}

/* The name of the zip asset shelf_release takes (the first whose name ends in .zip and has room
 * for its bytes), from GitHub's releases/latest JSON; 0 when there is none. */
static int release_zipname(const char *json, char *out, unsigned n) {
    char name[128];
    for (const char *p = json_at(json, "\"assets\""); (p = json_at(p, "\"name\""));) {
        unsigned k = json_string(p, name, sizeof name) ? strlen(name) : 0;
        if (k > 4 && !strcmp(name + k - 4, ".zip")) {
            const char *s = json_at(p, "\"size\"");
            if (s && atoi(s) > 0) return k < n && (snprintf(out, n, "%s", name), 1);
        }
    }
    return 0;
}

/* GitHub's release JSON: the asset called name, its size and its SHA-256 (asset_sha's), from the
 * asset's own "size" and "digest". 0 when any is missing or not before the asset's last key, so
 * never the next asset's: a release without digests is not installed. */
int netupdate_asset(const char *json, const char *name, unsigned *size, char *sha) {
    char s[128];
    for (const char *p = json_at(json, "\"assets\""); (p = json_at(p, "\"name\""));) {
        if (!json_string(p, s, sizeof s) || strcmp(s, name)) continue;
        const char *end = strstr(p, "\"browser_download_url\""), *z = json_at(p, "\"size\"");
        if (!end || !z || z > end || !asset_sha(p, sha)) return 0;
        *size = (unsigned)atoi(z);
        return *size != 0;
    }
    return 0;
}

/* unzip -l's listing of what an install unpacks (busybox's and Info-ZIP's columns: the size, then
 * the name 21 bytes after it): the entries, *total their bytes; -1 for an absolute path, a ".."
 * component, or over cap bytes in all. busybox strips a leading "/" and "../" itself before both
 * listing and unpacking, so this catches only what it leaves. */
int shelf_unpacked(const char *listing, unsigned cap, unsigned *total) {
    unsigned long long sum = 0;
    int n = 0;
    for (const char *p = listing, *e; p && *p; p = *e ? e + 1 : e) {
        const char *s = p, *d;
        e = strstr(p, "\n") ?: p + strlen(p);
        while (*s == ' ') ++s;
        for (d = s; *d >= '0' && *d <= '9'; ++d) {}
        if (d == s || d[0] != ' ' || d[1] != ' ' || d[2] < '0' || d[2] > '9' || e - d <= 21)
            continue; /* the header, its rules and the total */
        sum += (unsigned)atoi(s);
        ++n;
        if (d[21] == '/') return -1;
        for (const char *c = d + 21, *q; c <= e; c = q + 1) {
            for (q = c; q < e && *q != '/'; ++q) {}
            if (q - c == 2 && c[0] == '.' && c[1] == '.') return -1;
        }
    }
    if (sum > cap) return -1;
    *total = (unsigned)sum;
    return n;
}

/* Whether path is one of list's n bytes of NUL-terminated lines. */
int shelf_listed(const char *list, unsigned n, const char *path) {
    for (const char *p = list; p && p < list + n; p += strlen(p) + 1)
        if (!strcmp(p, path)) return 1;
    return 0;
}

/* A file of lines (find's), each NUL-terminated in place; n its bytes. */
static char *lines(const char *path, unsigned *n) {
    char *p = read_all(path, 4u << 20, n);
    for (unsigned i = 0; p && i < *n; ++i)
        if (p[i] == '\n') p[i] = 0;
    return p;
}

/* unzip with opts (and the shell's redirect, after) on row i's download: only its folder (an app's,
 * or a theme's Q2Pod/themes/<id>), never macOS's ._ files or the kept paths. */
static int unzip(int i, const char *opts, const char *after) {
    char cmd[400], dir[32];
    int th = i >= TH_ROW;
    snprintf(dir, sizeof dir, "Q2Pod/themes/%s", sh_id(i));
    snprintf(cmd, sizeof cmd, UNZIP " %s " STAGING "/%s.part '%s/*' -x '*/._*' %s%s", opts,
             sh_id(i), th ? dir : apps[i].dir, th ? "" : apps[i].keep, after);
    return system(cmd);
}

static void staged(char *out, unsigned n, int i, const char *ext) {
    snprintf(out, n, STAGING "/%s%s", sh_id(i), ext);
}

/* The download's listing checked: SH_OK and the bytes it unpacks to in *total (SH_CAP at most, a
 * theme's TH_UNPACK_MAX in TH_FILES entries at most), or SH_BAD. */
int shelf_list(int i, unsigned *total) {
    char path[96], after[100];
    unsigned n = 0;
    staged(path, sizeof path, i, ".list");
    snprintf(after, sizeof after, " > %s", path);
    char *listing = unzip(i, "-l -qq", after) ? 0 : read_all(path, 1u << 20, &n);
    int entries =
        listing ? shelf_unpacked(listing, i >= TH_ROW ? TH_UNPACK_MAX : SH_CAP, total) : -1;
    free(listing);
    unlink(path);
    return entries > 0 && (i < TH_ROW || entries <= TH_FILES) ? SH_OK : SH_BAD;
}

/* Unpacked into staging/<id>/. ponytail: the card is FAT32 or exFAT, neither holding symlinks or
 * special files: busybox fails on one (its own error), so nothing checks for them. */
int shelf_unpack(int i) {
    char dir[96], opts[112];
    staged(dir, sizeof dir, i, "");
    mkdir(dir, 0755);
    snprintf(opts, sizeof opts, "-o -qq -d %s", dir);
    return unzip(i, opts, "") ? SH_CARD : SH_OK;
}

static void app_file(char *out, unsigned n, const char *id, const char *ext) {
    snprintf(out, n, SH_DIR "/apps/%s%s", id, ext);
}

/* One staged file (rel, from the card's root) renamed over the card's, its folders made.
 * 0 when moved. */
static int move(int i, const char *rel) {
    char from[512], to[512];
    int at = (int)strlen(CARD "/"),
        a = snprintf(from, sizeof from, STAGING "/%s/%s", apps[i].id, rel),
        b = snprintf(to, sizeof to, CARD "/%s", rel);
    /* rel is a line of the staged list, a card file an app can write: nothing made off the card */
    if (a < 0 || a >= (int)sizeof from || b < 0 || b >= (int)sizeof to || !card_path(to)) return 1;
    for (char *s = to + at; (s = strstr(s, "/")); *s++ = '/') *s = 0, mkdir(to, 0755);
    return rename(from, to) != 0;
}

/* Every staged file into place, the binary last (a rename: never half there), then the list of them
 * as .q2/apps/<id>.files. ponytail: a power cut part way leaves the files moved so far, the old tag
 * and list; a release that drops a file leaves the old one on the card and off the list. */
int shelf_place(int i) {
    char cmd[256], list[96], files[96];
    unsigned n = 0;
    int err = 0;
    if ((unsigned)i >= SH_MAX) return SH_BAD; /* an app's row only: install's */
    staged(list, sizeof list, i, ".files");
    app_file(files, sizeof files, apps[i].id, ".files");
    snprintf(cmd, sizeof cmd, "cd " STAGING "/%s && find %s -type f > %s", apps[i].id, apps[i].dir,
             list);
    char *rel = system(cmd) ? 0 : lines(list, &n);                /* FAT names hold no newline */
    for (int last = 0; rel && last < 2 && !(last && err); ++last) /* no new binary by a part set */
        for (const char *p = rel; p < rel + n; p += strlen(p) + 1) {
            int bin = *apps[i].bin && !strcmp(p, apps[i].bin);
            if (bin == last) err |= move(i, p);
        }
    free(rel);
    err = !rel || !n || err || rename(list, files);
    system("sync");
    return err ? SH_CARD : SH_OK;
}

/* q2app's removes=: one more card folder of app i's own, ".<id>-<word>", deleted with it, as a
 * helper folder the app makes itself (Toolbox's .toolbox-apply). A name not under the app's id
 * and a dash, not one valid_id passes, or a listed app's is ignored, so no app names Music or
 * another app. Boot to's app gone, S90play starts Q2 Pod (build.py BOOT_HOOK). */
static void remove_extra(int i) {
    char path[96], raw[512], name[32];
    snprintf(path, sizeof path, CARD "/%s/q2app", apps[i].dir);
    if (!state_read(path, raw, sizeof raw)) return;
    field(raw, "removes", name, sizeof name);
    for (char *c = name; *c; ++c)
        if (*c == '\r') *c = 0; /* a CRLF line's */
    unsigned n = strlen(apps[i].id);
    if (!valid_id(name) || strncmp(name, apps[i].id, n) || name[n] != '-') return;
    for (int j = 0; j < shelf_n; ++j)
        if (!strcmp(apps[j].dir + 1, name)) return;
    snprintf(path, sizeof path, "rm -rf '" CARD "/.%s'", name);
    system(path);
}

/* Remove: app i's listed files, but those another app lists too (two fonts are both Rockbox's and
 * the themes'), then the folders that left empty, up to and with its own; then its list and tag.
 * A card app's folder goes whole, with what the app saved there (a login among it). A listed path
 * with a ".." segment is skipped: it can name a file off the card, and this runs as root. */
void shelf_remove(int i) {
    char path[512];
    unsigned n = 0, m[SH_MAX] = { 0 };
    char *other[SH_MAX] = { 0 };
    for (int j = 0; j < shelf_n; ++j)
        if (j != i)
            app_file(path, sizeof path, apps[j].id, ".files"), other[j] = lines(path, &m[j]);
    if (*apps[i].bin) { /* first: a part remove still boots Q2 Pod */
        snprintf(path, sizeof path, CARD "/%s", apps[i].bin);
        unlink(path);
    }
    app_file(path, sizeof path, apps[i].id, ".files");
    char *list = lines(path, &n);
    for (const char *p = list; p && p < list + n; p += strlen(p) + 1) {
        int shared = 0;
        for (int j = 0; j < shelf_n; ++j) shared |= shelf_listed(other[j], m[j], p);
        snprintf(path, sizeof path, CARD "/%s", p);
        if (!*p || !card_path(path))
            continue; /* the list is a card file, an app's to write: nothing off the card */
        if (!shared) unlink(path);
        for (char *s; (s = strrchr(path, '/')) > path + strlen(CARD);) {
            *s = 0;
            if (rmdir(path)) break; /* not empty: nor is any folder above */
        }
    }
    free(list);
    for (int j = 0; j < shelf_n; ++j) free(other[j]);
    /* dir is shelf_sources' checked ".<id>". ponytail: addon_quit waits QUIT_MS (20 s), so an app
     * still saving on its TERM past that can write files back. */
    if (!special_id(apps[i].id)) {
        remove_extra(i); /* first: its q2app goes with the folder */
        snprintf(path, sizeof path, "rm -rf '" CARD "/%s'", apps[i].dir);
        system(path);
    }
    app_file(path, sizeof path, apps[i].id, ".files");
    unlink(path);
    app_file(path, sizeof path, apps[i].id, ".tag");
    unlink(path);
}

#ifndef PEQ_HOST
#include "offsets.inc"
#include "stock.h"

/* path's SHA-256 as 64 hex digits in hex (65 bytes) and its bytes in *size, read back in SHA_CHUNK
 * pieces; 0 when it can't be read whole. */
#define SHA_CHUNK (1u << 14)
int netupdate_sha256(const char *path, char *hex, unsigned *size) {
    unsigned char *buf = calloc(1, SHA_CHUNK), digest[32] = { 0 };
    void *ctx = calloc(1, 128),
         *f = buf && ctx ? fopen(path, "rb") : 0; /* stock's sha256_t, 0x68 bytes */
    unsigned n = SHA_CHUNK, total = 0;
    if (f) tk_sha256_init(ctx);
    while (f && n == SHA_CHUNK) {
        total += n = fread(buf, 1, SHA_CHUNK, f);
        tk_sha256_hash(ctx, buf, n);
    }
    int ok = f && !ferror(f);
    if (f) fclose(f), tk_sha256_done(ctx, digest);
    free(buf);
    free(ctx);
    for (int i = 0; i < 64; ++i) hex[i] = "0123456789abcdef"[digest[i / 2] >> (i & 1 ? 0 : 4) & 15];
    hex[64] = 0;
    *size = total;
    return ok;
}

#define NU_REPO                                                                                    \
    "https://github.com/" Q2POD_REPO "/releases/latest" /* tools/build.py --update-repo */
#define NU_API "https://api.github.com/repos/" Q2POD_REPO "/releases/tags/"
#define NU_GET "https://github.com/" Q2POD_REPO "/releases/download/"
#define NU_ASSET "update.tar"
#define NU_FILE "/mnt/mmc/update.tar"
#define NU_JSON "/tmp/q2-update.json"
#define NU_BATTERY 16 /* percent: under it, off a charger, stock's updater refuses to flash */
#define NU_TRIES 3    /* tries in a row that add nothing to the part, before a press gives up */
#define SH_RESERVE (64ull << 20) /* left free on the card beyond a download or what it unpacks */

enum {
    NU_IDLE,
    NU_RUNNING,
    NU_DONE,
    NU_LATEST,
    NU_NET,
    NU_MISSING,
    NU_CARD,
    NU_CANCELLED,
    NU_BUSY,
    NU_SPACE,
    NU_BAD
};

static struct {
    unsigned long thread;
    volatile int state, cancel, percent; /* cancel, percent: progress()'s pair */
    volatile int stage; /* for the label: 1 the tar is coming, 2 it is read back, 3 between tries */
    volatile int base;  /* the percentage the part held when this try began */
    unsigned need;      /* NU_SPACE's MB */
    widget_t *label;    /* the row's label while System Update is open, for the percentage */
} nu __attribute__((section(".scratch")));

extern int stock_fwupdate_trampoline(widget_t *win, void *ctx);

/* The notice (netupdate_poll): with Wi-Fi on, now and then the latest release's tag, kept when it
 * is newer than this build; Home tells of it once a release and System Update's row names it. */
#define NU_TOLD "/mnt/data/q2-update.told" /* the tag Home last told of */
#define NU_POLL_MS 2000u
#define NU_EVERY_MS (24u * 60 * 60 * 1000) /* between checks that reached GitHub */
#define NU_AGAIN_MS (60u * 60 * 1000)      /* after one that didn't */

static struct {
    unsigned at, polled; /* time_now_ms of the last check and the last poll; 0 none */
    volatile int busy;   /* the check's thread runs: tag is its */
    int ok, read;        /* the last check reached GitHub; told is NU_TOLD's */
    char tag[16], told[16];
} nc __attribute__((section(".scratch")));

/* curl's WRITEFUNCTION into a FILE; tidal.c's too */
unsigned curl_save(const void *data, unsigned size, unsigned n, void *file) {
    return fwrite(data, size, n, file) * size;
}

/* xfer: a cancel flag followed by a percentage, nu's or the Apps page's. */
static int progress(void *xfer, long long total, long long now, long long c, long long d) {
    volatile int *x = xfer;
    if (total >= 1024)
        x[1] = (unsigned)(now >> 10) * 100 / (unsigned)(total >> 10); /* KB: 32-bit math */
    return x[0];
}

/* One transfer: the latest tag (url without asset, headers only, no redirect) or the asset to file,
 * from its byte `from` on (HTTP Range) when the file holds those before it. With xfer, curl's
 * progress calls read its cancel, a header-only request's too, so a press ends one that hangs
 * (connecting, or waiting for an answer) at once rather than at its timeout. curl's own code. With
 * keep (header-only requests alone: a download's options would stay set), the handle is *keep's,
 * made there if none, and stays there for the caller to clean up, so the next request goes on its
 * connection, or resumes its TLS session on a new one. */
static int fetch_on(void **keep, const char *url, void *file, char *tag, unsigned n, long *code,
                    volatile int *xfer, long from) {
    void *c = keep && *keep ? *keep : tls_easy(url, 15, file ? 0 : 30); /* header-only: 30 s */
    char *location = 0;
    if (!c) return 1;
    curl_easy_setopt(c, 10002, url);     /* URL: a kept handle has the last one */
    curl_easy_setopt(c, 10018, "Q2Pod"); /* USERAGENT */
    /* xfer is nu's or sh's, both static, so the callback's pointer is good for every call */
    if (xfer) {
        curl_easy_setopt(c, 20219, progress); /* XFERINFOFUNCTION */
        curl_easy_setopt(c, 10057, xfer);     /* XFERINFODATA */
        curl_easy_setopt(c, 43, 0L);          /* NOPROGRESS off, for it */
    }
    if (file) {
        curl_easy_setopt(c, 52, 1L);           /* FOLLOWLOCATION: to the asset host */
        curl_easy_setopt(c, 20011, curl_save); /* WRITEFUNCTION */
        curl_easy_setopt(c, 10001, file);      /* WRITEDATA */
        curl_easy_setopt(c, 19, 1024L);        /* LOW_SPEED_LIMIT: a stalled transfer ends */
        curl_easy_setopt(c, 20, 30L);          /* LOW_SPEED_TIME */
        if (from) { /* RESUME_FROM: curl fails a reply that isn't the range */
            curl_easy_setopt(c, 21, from);
            curl_easy_setopt(
                c, 45, 1L); /* FAILONERROR: a 403/429/5xx keeps the part, not its error page */
        }
    } else {
        curl_easy_setopt(c, 44, 1L); /* NOBODY */
    }
    /* curl itself fails a body shorter than its Content-Length (PARTIAL_FILE). */
    int err = curl_easy_perform(c);
    if (!err) err = curl_easy_getinfo(c, 0x200002, code);            /* RESPONSE_CODE */
    if (!err && tag && !curl_easy_getinfo(c, 0x10001f, &location)) { /* REDIRECT_URL */
        const char *t = netupdate_tag(location);
        tk_snprintf(tag, n, "%s", t ? t : "");
    }
    if (keep)
        *keep = c;
    else
        curl_easy_cleanup(c);
    return err;
}

/* url's body (1 MB at most) through the file tmp, NUL-terminated; 0 unless a whole 200. */
static char *get_by(const char *url, long *code, const char *tmp, volatile int *xfer) {
    unsigned n = 0;
    void *f = fopen(tmp, "wb");
    int err = !f || fetch_on(0, url, f, 0, 0, code, xfer, 0);
    err = (f && fclose(f)) || err;
    char *body = err || *code != 200 ? 0 : read_all(tmp, 1u << 20, &n);
    unlink(tmp);
    /* NOLINTNEXTLINE(clang-analyzer-security.ArrayBound): percent follows cancel in nu and sh */
    xfer[1] = 0;
    return body;
}

/* SH_OK when the card has bytes and SH_RESERVE free; else SH_SPACE and *need the MB short. */
static int room(unsigned long long bytes, unsigned *need) {
    unsigned fs[32] = { 0 }; /* statfs, MIPS o32: f_bsize word 1, f_bavail word 7 */
    if (statfs(CARD, fs)) return SH_CARD;
    unsigned long long have = (unsigned long long)fs[7] * fs[1], want = bytes + SH_RESERVE;
    if (have >= want) return SH_OK;
    *need = (unsigned)((want - have + (1u << 20) - 1) >> 20);
    return SH_SPACE;
}

/* A press's work, to the state it ends in. The old update.tar stays until the new one is whole:
 * only a part of the release's size and SHA-256, as the card gives it back, is renamed over it. */
static int update(void) {
    char tag[64] = "", url[256], want[65], got[65];
    unsigned size = 0, n = 0;
    long code = 0;
    if (fetch_on(0, NU_REPO, 0, tag, sizeof tag, &code, &nu.cancel, 0) || code != 302 || !*tag)
        return nu.cancel ? NU_CANCELLED : NU_NET; /* a cancel ends this request itself */
    /* Tags are single-digit x.y.z, so strcmp orders them: nothing older than this build, which
     * stock's updater would flash. Q2POD_TAG is empty in --dev builds, which take any tag.
     * ponytail: a beta (BETA in tools/build.py) refuses its own version's release too, so its
     * testers install that from the card; take an equal tag under a beta if they shouldn't have to.
     */
    if (*Q2POD_TAG && strcmp(tag, Q2POD_TAG) <= 0) return NU_LATEST;
    if (nu.cancel) return NU_CANCELLED; /* pressed while checking, or the page was left */
    /* That tag's release, for what GitHub recorded of its update.tar; then the tar by the same tag,
     * so a release published meanwhile can't pair one's bytes with the other's digest. */
    snprintf(url, sizeof url, NU_API "%s", tag);
    char *json = get_by(url, &code, NU_JSON, &nu.cancel);
    int found = json != 0, listed = netupdate_asset(json, NU_ASSET, &size, want);
    free(json);
    if (nu.cancel) return NU_CANCELLED;
    if (!found) /* 60 unauthenticated API requests an hour */
        return code == 403 || code == 429 ? NU_BUSY : code == 404 ? NU_MISSING : NU_NET;
    if (!listed) return NU_MISSING;
    /* Room for the tar and for stock's unpacking of it beside it. ponytail: an old update.tar the
     * new one replaces isn't counted as room. */
    long held = file_size(NU_FILE ".part"); /* its bytes are already out of the free room */
    unsigned long long left = 2ull * size - (held < 0 || (unsigned long)held > size ? 0 : held);
    int r = card_mounted() ? room(left, &nu.need) : SH_CARD;
    if (r) return r == SH_SPACE ? NU_SPACE : NU_CARD;
    snprintf(url, sizeof url, NU_GET "%s/" NU_ASSET, tag);
    /* The tar, each try carrying on from what the part holds: a try before it in this press, or
     * what a lost connection, a power cut or leaving the page left on the card. A part already
     * whole is only read back. Whatever a part holds (an older release's start, a card's stale
     * blocks), the read-back alone decides. ponytail: a part of another release costs the rest of
     * this one's download before it is found damaged and deleted. */
    int state = NU_RUNNING, tries = 0;
    while (state == NU_RUNNING) {
        long have = file_size(NU_FILE ".part");
        if (have < 0 || (unsigned long)have > size) have = 0; /* none, or not this release's */
        if ((unsigned long)have == size) break;
        void *f = fopen(NU_FILE ".part", have ? "ab" : "wb");
        if (!f) return NU_CARD;
        nu.base = (int)((unsigned)(have >> 10) * 100 / ((size >> 10) + 1)); /* KB: 32-bit math */
        nu.percent = 0, nu.stage = 1;
        int err = fetch_on(0, url, f, 0, 0, &code, &nu.cancel, have), bad = ferror(f);
        bad =
            fflush(f) || fsync(fileno(f)) || bad; /* a part cut short too: it is carried on from */
        bad = fclose(f) || bad;
        if (nu.cancel)
            state = NU_CANCELLED;
        else if (bad)
            state = NU_CARD;
        else if (!err && code == (have ? 206 : 200))
            break;
        else if (!err && !have)
            state = NU_MISSING;
        else {
            /* A reply that wasn't the range asked for (curl's RANGE_ERROR, or no 206) left the
             * part unusable: the next try starts it again. */
            if (!err || err == 33) unlink(NU_FILE ".part");
            tries = file_size(NU_FILE ".part") > have ? 0 : tries + 1;
            nu.stage = 3;
            for (int i = 0; tries < NU_TRIES && i < 50 && !nu.cancel; ++i) usleep(100000); /* 5 s */
            if (tries == NU_TRIES || nu.cancel) state = nu.cancel ? NU_CANCELLED : NU_NET;
        }
    }
    if (state == NU_RUNNING) {
        nu.stage = 2;
        state = !netupdate_sha256(NU_FILE ".part", got, &n) ? NU_CARD
                : n != size || strcmp(got, want)            ? NU_BAD
                                                            : NU_DONE;
    }
    /* Read once, after the close and the check: a press while the card took the last bytes (the
     * fsync of the whole part, seconds on a slow card, the label at 100%) or gave them back is a
     * cancel too, not "Can't write". */
    if (nu.cancel) state = NU_CANCELLED;
    if (state == NU_DONE) {
        if (rename(NU_FILE ".part", NU_FILE)) state = NU_CARD;
        void *dir = fopen("/mnt/mmc", "r"); /* the rename's directory entry, before stock flashes */
        if (dir) fsync(fileno(dir)), fclose(dir);
    }
    /* Kept for the next press to carry on from: what the network left, and what leaving the page
     * did (nu.cancel 2). A press's own cancel, a card error and a damaged part delete it. */
    if (state != NU_DONE && state != NU_NET && nu.cancel != 2) unlink(NU_FILE ".part");
    return state;
}

static void *worker(void *unused) {
    nu.state = update();
    return 0;
}

static void show(const char *text) {
    if (nu.label) widget_set_text_utf8(nu.label, text);
}

/* The row at rest: the newer release a check found, else its own name. */
static void named(void) {
    char s[96];
    if (!nc.busy && *nc.tag)
        tk_snprintf(s, sizeof s, tr("Update to %s"), nc.tag), show(s);
    else if (nu.label)
        widget_set_tr_text(nu.label, "update_online");
}

static int wait_done(const void *unused) {
    static const char *const said[] = {
        [NU_LATEST] = N_("Latest firmware installed"),
        [NU_NET] = N_("Can't reach GitHub"),
        [NU_MISSING] = N_("No update for this build"),
        [NU_CARD] = N_("Can't write to the card"),
        [NU_CANCELLED] = N_("Download cancelled"),
        [NU_BUSY] = N_("GitHub is busy, try later"),
        [NU_BAD] = N_("The download was damaged, try again"),
    };
    char s[112];
    if (nu.state == NU_RUNNING) {
        reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off; not the screen's */
        int percent = nu.base + nu.percent * (100 - nu.base) / 100; /* of the whole tar */
        tk_snprintf(s, sizeof s, tr("Downloading %d%%"), percent);
        show(nu.cancel             ? tr("Cancelling…")
             : nu.stage == 3       ? tr("Reconnecting…")
             : nu.stage == 2       ? tr("Verifying…")
             : nu.stage && percent ? s
                                   : tr("Checking…"));
        return 8; /* RET_REPEAT */
    }
    pthread_join(nu.thread, 0);
    int state = nu.state;
    nu.state = NU_IDLE;
    if (state == NU_LATEST && !nc.busy) *nc.tag = 0; /* a press's answer is the newer */
    named();
    if (state == NU_SPACE)
        tk_snprintf(s, sizeof s, tr("Needs %u MB more space"), nu.need), toast(s);
    else if (state != NU_DONE)
        toast(tr(said[state]));
    else if (nu.label)
        fwupdate_tf(); /* stock's TF card update: its battery check and confirm */
    else
        toast(tr("Update downloaded: use TF card update"));
    return 0;
}

/* A second press cancels: the transfer ends at its next progress call. */
static int online_click(void *ctx, event_t *event) {
    if (nu.state == NU_RUNNING) {
        nu.cancel = 1;
        show(tr("Cancelling…"));
        /* NOLINTNEXTLINE(bugprone-branch-clone): empty, as need_link's below: each says why */
    } else if (nu.state != NU_IDLE) {
        /* ended, not yet joined by wait_done */
    } else if (I(g_power_capacity, 0) < NU_BATTERY && !g_usbdet_value) {
        /* before the download, as stock's updater after it */
        toast(tr("Charge the battery first"));
    } else if (!need_link(online_click, ctx)) {
        /* held for Smart Wi-Fi's link (a press while it waits takes its place), or none */
    } else {
        nu.cancel = nu.percent = nu.stage = nu.base = 0;
        nu.state = NU_RUNNING;
        if (pthread_create(&nu.thread, 0, worker, 0)) {
            nu.state = NU_IDLE;
            toast(tr("Can't start the download"));
        } else {
            show(tr("Checking…"));
            timer_add(wait_done, (void *)0, 500);
        }
    }
    return 0;
}

/* Leaving the page cancels: the card may be unmounted or shared over USB next. As 2, unless a press
 * cancelled already: the part, closed by then, stays for the next press to carry on from. */
static int label_gone(void *ctx, event_t *event) {
    if (nu.label == ctx) nu.label = 0, nu.cancel = nu.cancel ? nu.cancel : 2;
    return 0;
}

/* systemset_fwupdate_page_init: stock's two rows (0x4c8760), each button named by its index, which
 * stock's click (0x4c85cc) reads with atoi: 0 TF card update, 1 Shanling's server. Renamed "2", the
 * second does nothing in stock's click and ours runs. */
int ringnav_fwupdate(widget_t *win, void *ctx) {
    static const char *const icons[] = { 0 };
    int result = stock_fwupdate_trampoline(win, ctx);
    widget_t *view = win ? widget_lookup(win, "scroll_view_fwupdate", 1) : (void *)0;
    widget_t *button = view && widget_count_children(view) == 2
                           ? widget_get_child(widget_get_child(view, 1), 0)
                           : 0;
    if (button) {
        widget_set_name(button, "2");
        widget_on(button, EVT_CLICK, online_click, 0);
        nu.label = widget_get_child(button, 0);
        widget_on(nu.label, EVT_DESTROY, label_gone, nu.label);
        if (nu.state == NU_RUNNING)
            show(tr("Downloading…"));
        else if (*nc.tag)
            named(); /* else stock's name, as it built the row */
        pod_rows(win, "scroll_view_fwupdate", POD_REMIND_DAILY, 1, icons);
    }
    return result;
}

static void *nc_worker(void *unused) {
    char tag[64] = "";
    long code = 0;
    int ok = !fetch_on(0, NU_REPO, 0, tag, sizeof tag, &code, 0, 0) && code == 302 && *tag;
    if (ok) tk_snprintf(nc.tag, sizeof nc.tag, "%s", strcmp(tag, Q2POD_TAG) > 0 ? tag : "");
    nc.ok = ok;
    nc.busy = 0;
    return 0;
}

/* power_poll: a release newer than this build told without a press. Only while Wi-Fi is on anyway
 * (Smart Wi-Fi's radio isn't woken for it), Network Update's header-only request for the latest tag
 * (no API request), a day apart, an hour after one that failed. Once a release, on Home with the
 * screen on; the tag is recorded first, so a toast missed isn't shown again. --dev builds have no
 * tag to compare and check nothing. System Update's Update Notifications Off checks nothing either,
 * and takes back a tag found: its row stops reading "Update to X". */
void netupdate_poll(void) {
    unsigned now = time_now_ms();
    unsigned long tid;
    char s[224];
    if (!*Q2POD_TAG) return;
    if (!pod_value(POD_REMIND_DAILY)) { /* not while a check thread owns the tag, as named() */
        if (!nc.busy) *nc.tag = 0, nc.at = 0; /* back On: check at once */
        return;
    }
    if (nc.busy || (nc.polled && now - nc.polled < NU_POLL_MS)) return;
    nc.polled = now | !now;
    widget_t *top = window_manager_get_top_window(window_manager());
    if (*nc.tag && g_backlight_status && top &&
        !tk_strcmp(widget_get_prop_str(top, "name", ""), "home_page")) {
        if (!nc.read) nc.read = 1, BLOB_IO(NU_TOLD, nc.told, 0);
        if (strncmp(nc.told, nc.tag, sizeof nc.tag)) {
            memcpy(nc.told, nc.tag, sizeof nc.told);
            BLOB_IO(NU_TOLD, nc.told, 1);
            tk_snprintf(s, sizeof s, tr("Q2 Pod %s is out: System Update → Network update"),
                        nc.tag);
            toast(s);
            return;
        }
    }
    if ((nc.at && now - nc.at < (nc.ok ? NU_EVERY_MS : NU_AGAIN_MS)) || nu.state == NU_RUNNING ||
        get_wifisignal() <= 0)
        return;
    nc.at = now | !now, nc.busy = 1;
    if (pthread_create(&tid, 0, nc_worker, 0))
        nc.busy = 0;
    else
        pthread_detach(tid);
}

/* The App Store (Library's row): its Apps, Games and Themes tabs (app_store.c draws them), then
 * Check for Updates, Update All while an app offers Update, and a row per app or theme of the open
 * tab, by name: its name over its GitHub owner (a theme's, nothing), or what is
 * happening to it, and its state at the row's end. One job at a time on one thread: a check (the
 * list, then the latest tags) on opening or from Check for Updates, an install, a remove or Setup's
 * language pack (shelf_languages). An
 * install or update pressed while a job runs, and Update All's, wait their turn (sh.wait). Leaving
 * the page leaves them running; their progress shows when the page opens again. */
#define SH_JSON "/tmp/q2-shelf.json"
#define SH_LIST SH_DIR "/sources.list" /* the last list fetched, for the page offline */
/* 中文版：清单读本仓库的 sources.list —— 上游那份原样，只把 [Languages] 换成我们的中文语言包
 * （合并上游时 sources.list 跟着上游走，别整份取回 upstream 的 URL）。 */
#define SH_LIST_URL "https://raw.githubusercontent.com/Zoezo01/q2-pod-zh/main/sources.list"
#define SH_CUSTOM SH_DIR "/custom-sources.list" /* the user's own, never fetched or copied */
#define TH_REPO "DiamondBond/q2-pod-themes"     /* the themes' list and their releases */
#define TH_URL "https://raw.githubusercontent.com/" TH_REPO "/main/themes.list"
#define TH_GET "https://github.com/" TH_REPO "/releases/download/"
#define TH_LIST SH_DIR "/themes.list" /* the last list fetched with a theme in it */
#define TH_CAP (1u << 16)             /* the most of it kept or read */
#define TH_DIR CARD "/Q2Pod/themes"
#define SH_STALE_MS (10 * 60 * 1000ull)
#define SH_RECHECK_MS (60 * 1000ull) /* Check for Updates' least gap: a request per tagged app */
#define SH_LOST 2 /* apps in a row with no answer from GitHub: a check ends there */
enum { JOB_CHECK = 1, JOB_INSTALL, JOB_REMOVE, JOB_LANG };
enum { ST_INSTALL, ST_UPDATE, ST_INSTALLED };
/* map's rows that are no app: Check for Updates, the first, and Update All under it */
enum { ROW_CHECK = SH_MAX, ROW_ALL };

static struct {
    unsigned long thread;
    volatile int running, cancel, percent, stage, result; /* cancel, percent: progress()'s pair */
    int job, app, armed, rows, n, map[SH_MAX + 2];        /* map: app, theme or ROW_CHECK/ALL */
    int manual;                                           /* the check is Check for Updates' */
    unsigned need;                                        /* SH_SPACE's MB */
    unsigned long long checked;                           /* now_ms_on(7) of the last whole check */
    shelf_app next[SH_MAX]; /* the check's list (n apps), the page's once the check ends */
    widget_t *page, *row[SH_MAX + 2];
    int tab;                      /* open: 0 Apps, 1 Games, 2 Themes; kept while the Q2 is on */
    widget_t *strip;              /* the tabs (app_store.c store_tabs) */
    int clicks;                   /* sh_click's running, which a job's end waits for (sh_wait) */
    int queue[NEEDS_MAX], queued; /* the apps a finished install needs, not yet installed */
    int chained;                  /* the job running is one of those, not the user's */
    char needer[32];              /* the app that needs them */
    int wait[SH_MAX], waiting;    /* installs pressed while a job ran, and Update All's, in turn */
    int updates;                  /* the apps whose rows offer Update, both tabs' (sh_rows) */
    const char *note; /* the theme job's toast for the pick (theme_sync, theme_removing), else 0 */
} sh __attribute__((section(".scratch")));

/* Whether row i is app id's: a theme's row (sh.app, TH_ROW on) is none. */
static int is(int i, const char *id) {
    return (unsigned)i < TH_ROW && i < shelf_n && !strcmp(apps[i].id, id);
}

static int sh_find(const char *id) {
    for (int i = 0; i < shelf_n; ++i)
        if (is(i, id)) return i;
    return -1;
}

/* The folder (".<id>") an install or remove is replacing, else 0: addon.c starts no app there. The
 * language pack's job has no app (-1) until its list is in (languages); a theme's has none. */
const char *shelf_busy(void) {
    return sh.running && sh.job != JOB_CHECK && (unsigned)sh.app < SH_MAX ? apps[sh.app].dir : 0;
}

/* Row i's name: app i's, or theme row i's. */
static const char *sh_name(int i) {
    return i >= TH_ROW ? shelf_themes[i - TH_ROW].name : apps[i].name;
}

/* The folder a remove is deleting or an install moving into place (stage 3 on), else 0: addon.c
 * opens no page there. */
const char *shelf_moving(void) { return sh.stage >= 3 ? shelf_busy() : 0; }

/* glibc 2.28 MIPS o32 stat v3: st_mode at byte 20; 0 when path is missing. */
unsigned file_mode(const char *path) {
    unsigned info[36];
    return __xstat(3, path, info) ? 0 : info[5] & 0170000;
}

static char *get(const char *url, long *code) { return get_by(url, code, SH_JSON, &sh.cancel); }

/* The release's tag (also a->latest), its zip's URL and size, and its SHA-256, "" where GitHub
 * gives none. */
static int release(shelf_app *a, char *tag, char *url, unsigned *size, char *sha) {
    char api[160];
    long code = 0;
    snprintf(api, sizeof api, "https://api.github.com/repos/%s/releases/latest", a->repo);
    char *json = get(api, &code);
    int r = !json ? SH_NET : shelf_release(json, tag, 32, url, 256, size, sha) ? SH_OK : SH_MISSING;
    if (!r && langpack(a)) { /* 中文版: 语言包的版本是资产名 langs-zh-<版本>.zip 里的版本号，不是
                                Release tag */
        char asset[128], ver[32];
        if (release_zipname(json, asset, sizeof asset) && langpack_ver(asset, ver, sizeof ver))
            snprintf(tag, 32, "%s", ver);
        else
            r = SH_BAD; /* the zip's name carries no version: say so rather than record the firmware
                           tag */
    }
    if (code == 404) r = SH_MISSING;             /* no release */
    if (code == 403 || code == 429) r = SH_BUSY; /* 60 unauthenticated requests an hour */
    free(json);
    if (!r) snprintf(a->latest, sizeof a->latest, "%s", tag);
    return r;
}

/* A check's answer for a: the latest release's tag into a->latest from github.com's releases/latest
 * redirect, as Network Update's NU_REPO, so no API request. The API allows 60 an hour, and a check
 * of every app ran out part way: the list's end, the Games tab, kept no state until another check.
 * An install still asks the API (release) for its zip.
 * ponytail: the tag is the redirect's URL path segment, the .tag file the API's tag_name; a tag
 * with characters a URL escapes would read UPDATE after its install: decode it if one ever does.
 * A latest release with no zip reads UPDATE too, and its install says "No update for this build".
 */
static int latest(shelf_app *a, void **keep) {
    if (langpack(a)) { /* 中文版: ask the API for the release (its zip's asset name holds the pack's
                          version) */
        char tag[32], url[256], sha[65];
        unsigned size = 0;
        (void)keep;
        return release(a, tag, url, &size,
                       sha); /* latest becomes the pack's version, not the release tag */
    }
    char url[160], tag[32] = "";
    long code = 0;
    snprintf(url, sizeof url, "https://github.com/%s/releases/latest", a->repo);
    if (fetch_on(keep, url, 0, tag, sizeof tag, &code, &sh.cancel, 0))
        return sh.cancel ? SH_CANCELLED : SH_NET; /* a row's press ends the request itself */
    /* refused: no word on a release, so the one known stays */
    if (code == 403 || code == 429 || code >= 500) return SH_BUSY;
    if (code != 302 || !*tag) return SH_MISSING; /* no release: a redirect to /releases */
    snprintf(a->latest, sizeof a->latest, "%s", tag);
    return SH_OK;
}

/* Start each file on Apps. Keep the list's ids (even dropped ones) ahead of the card's.
 * The count; *own, the list's. No custom apps without a list. */
static int custom_sources(const char *list, shelf_app *out, int *own) {
    unsigned m = 0;
    *own = shelf_sources(list, out, SH_LIST_MAX);
    if (!*own) return 0;
    char *mine = read_all(SH_CUSTOM, 1u << 16, &m);
    int n = append_sources(mine, out, *own, *own + SH_CUSTOM_MAX);
    free(mine);
    return n;
}

/* themes.list's lines (its FORMAT.md), "id  version  level  Name", the fields two or more spaces
 * apart, into out: at most max, a line any field fails skipped whole ("#" starts a comment); the
 * count. The id is valid_id's (it names a card folder and goes into a URL and unzip's command), the
 * version 1 to 7 of a-z, A-Z, 0-9 and ._- (in the release's tag), the level a digit from 1 to
 * THEME_LEVEL (so no row is a theme this firmware would draw in part), the name 1 to 27 bytes with
 * no control byte. ponytail: an id listed twice is two rows of one folder; the themes' checker
 * refuses such a list. */
int shelf_themes_read(const char *text, shelf_theme *out, int max) {
    int n = 0;
    for (const char *p = text, *e; p && *p && n < max; p = *e ? e + 1 : e) {
        e = strstr(p, "\n") ?: p + strlen(p);
        const char *end = e, *q = p, *w[3];
        unsigned len[3], bad = 0;
        while (end > p && (unsigned char)end[-1] <= ' ') --end; /* "\r" too */
        for (int k = 0; k < 3; ++k) {
            const char *gap;
            for (w[k] = q; q < end && *q != ' '; ++q) {}
            len[k] = q - w[k];
            for (gap = q; q < end && *q == ' '; ++q) {}
            bad |= q - gap < 2;
        }
        shelf_theme t = { 0 };
        unsigned nn = end - q;
        bad |= len[0] >= sizeof t.id || len[1] >= sizeof t.version || !only(w[1], len[1], 2) ||
               len[2] != 1 || *w[2] < '1' || *w[2] > '0' + THEME_LEVEL || nn >= sizeof t.name;
        for (const char *c = q; c < end; ++c) bad |= (unsigned char)*c < ' ' || *c == 127;
        if (bad) continue;
        memcpy(t.id, w[0], len[0]), memcpy(t.version, w[1], len[1]), memcpy(t.name, q, nn);
        if (valid_id(t.id)) out[n++] = t;
    }
    return n;
}

/* The card's copy of themes.list into the Themes tab's rows, on the UI thread with no theme's job
 * running (the page opened with none, a check's end). */
static void th_load(void) {
    unsigned n = 0;
    char *text = read_all(TH_LIST, TH_CAP, &n);
    shelf_tn = shelf_themes_read(text, shelf_themes, TH_MAX);
    free(text);
}

/* Theme row i's state in dir (the card's TH_DIR, or a staged one): INSTALL without <id>/theme.txt
 * there, else INSTALLED when its version line (in the file's first 510 bytes, as FORMAT.md keeps
 * it) is the list's and UPDATE when it isn't or has none. */
static int th_state_in(const char *dir, int i) {
    char path[96], text[512], version[8];
    snprintf(path, sizeof path, "%s/%s/theme.txt", dir, sh_id(i));
    if (!state_read(path, text, sizeof text)) return ST_INSTALL;
    card_theme_words(text, "version ", version, sizeof version);
    return strcmp(version, shelf_themes[i - TH_ROW].version) ? ST_UPDATE : ST_INSTALLED;
}

/* Theme row i's folder off the card (from 0); or, given from (the staged themes folder, holding
 * <id>), the card's moved aside into staging (install's end deletes it), from's renamed into its
 * place, the old one moved back if that fails, and the pick's copies taken again (theme_sync: none
 * from a folder that isn't there; its toast in sh.note). SH_OK; SH_BAD, the card's folder
 * untouched, when from's would not read INSTALLED (no theme.txt, or not the list's version);
 * SH_CARD when the rename fails. */
static int th_move(int i, const char *from) {
    char cmd[64], old[64], staged_dir[96];
    if (!from) {
        snprintf(cmd, sizeof cmd, "rm -rf '" TH_DIR "/%s'", sh_id(i));
        return system(cmd), SH_OK;
    }
    if (th_state_in(from, i) != ST_INSTALLED) return SH_BAD;
    mkdir(CARD "/Q2Pod", 0755), mkdir(TH_DIR, 0755);
    snprintf(staged_dir, sizeof staged_dir, "%s/%s", from, sh_id(i));
    snprintf(old, sizeof old, STAGING "/%s.old", sh_id(i));
    snprintf(cmd, sizeof cmd, TH_DIR "/%s", sh_id(i));
    rename(cmd, old); /* none on a first install */
    int r = rename(staged_dir, cmd) ? (rename(old, cmd), SH_CARD) : SH_OK;
    system("sync");
    sh.note = theme_sync(sh_id(i));
    return r;
}

/* With a tag file ST_INSTALLED, or ST_UPDATE when the latest differs; -1 without one. */
static int sh_tagged(const shelf_app *a) {
    char path[96], tag[40];
    app_file(path, sizeof path, a->id, ".tag");
    state_read(path, tag, sizeof tag); /* "\n" and the tag */
    if (!tag[1]) return -1;
    return *a->latest && strcmp(tag + 1, a->latest) ? ST_UPDATE : ST_INSTALLED;
}

/* A check: the list fetched into sh.next with SH_CUSTOM's (custom_sources), kept as SH_LIST without
 * SH_CUSTOM's and with any app it dropped that is still installed (so it can be removed), else the
 * page's own; then the latest releases for apps with an installed tag. A dropped app is never asked
 * or installed: dropping it is what stops a taken-over repo's releases reaching a Q2
 * (GHSA-8wpr-pmqx-538x).
 * A listed app keeps the latest release the page knew for it, from the same repo, until this check
 * asks again: a check stopped part way (a row's press, or SH_LOST) or turned away (GitHub out of
 * reach, or refusing) leaves an UPDATE row as it was: read INSTALLED, its press would offer
 * removal. Whether every installed tag was checked: a list that failed is fetched again with the
 * next check. */
static int check(void) {
    char text[SH_LIST_MAX * 120 + 8];
    unsigned m = 0;
    long code = 0;
    char *list = get(SH_LIST_URL, &code);
    int own, n = custom_sources(list, sh.next, &own), mine = n, fresh = n > 0, ok = 1;
    free(list);
    if (!n) memcpy(sh.next, apps, sizeof apps), n = shelf_n; /* a bad list never replaces one */
    for (int k = 0; fresh && k < n; ++k) {
        int i = sh_find(sh.next[k].id);
        if (i >= 0 && !sh.next[k].dropped && !strcmp(apps[i].repo, sh.next[k].repo))
            memcpy(sh.next[k].latest, apps[i].latest, sizeof sh.next[k].latest);
    }
    /* The offline copy must fit the same list limit when read back, including removed apps. */
    for (int i = 0; fresh && i < shelf_n && own + (n - mine) < SH_LIST_MAX; ++i) {
        int listed = 0;
        for (int k = 0; k < n; ++k) listed |= !strcmp(sh.next[k].id, apps[i].id);
        if (!listed && sh_tagged(&apps[i]) >= 0)
            sh.next[n] = apps[i], sh.next[n].dropped = 1, *sh.next[n++].latest = 0;
    }
    for (int g = 0, said = 0; fresh && g < 2; ++g) /* the apps, then [Games] and the games */
        for (int k = 0; k < n; ++k)
            if (sh.next[k].game == g && (k < own || k >= mine))
                m += snprintf(text + m, sizeof text - m, "%s%s%s %s\n",
                              g && !said++ ? "[Games]\n" : "", sh.next[k].dropped ? "-" : "",
                              sh.next[k].repo, sh.next[k].name);
    if (fresh) mkdir(SH_DIR, 0755), blob_io(SH_LIST, SH_LIST ".tmp", text, m, 1);
    /* then the themes' list, kept as fetched when a line of it is a theme's (a bad list never
     * replaces one), for the UI thread to read at the check's end (th_load) */
    char *themes = fresh ? get(TH_URL, &code) : 0;
    shelf_theme one;
    m = themes ? strlen(themes) : 0;
    if (m < TH_CAP && shelf_themes_read(themes, &one, 1))
        blob_io(TH_LIST, TH_LIST ".tmp", themes, m, 1);
    free(themes);
    sh.n = n;
    /* one handle for the apps' requests, all to github.com */
    void *head = 0;
    for (int k = 0, lost = 0; k < n && !sh.cancel && lost < SH_LOST; ++k) {
        if (sh.next[k].dropped || sh_tagged(&sh.next[k]) < 0) continue;
        int r = latest(&sh.next[k], &head);
        lost = r == SH_NET ? lost + 1 : 0;
        if (r == SH_MISSING) { /* checked: no release yet */
            *sh.next[k].latest = 0;
            continue;
        }
        ok &= !r;
        if (!sh.result) sh.result = r; /* SH_NET or SH_BUSY, for sh_told */
    }
    if (head)
        curl_easy_cleanup(head);
    else if (!fresh) /* no list fetched and no installed tag checked: let the next press retry */
        sh.result = SH_NET, ok = 0;
    return ok;
}

/* Whether the list as it is now, fetched for this install, still names app i's repo: SH_OK, SH_NET
 * with no list to be had, SH_MISSING once the repo is dropped or gone from it, SH_CANCELLED when
 * cancelled meanwhile. The page's list may be the card's of days ago (opened with no Wi-Fi, the
 * opening check stopped by a press, or the list out of reach while GitHub's API answered;
 * GHSA-8wpr-pmqx-538x).
 * ponytail: an install needs raw.githubusercontent.com as well as the API; a network that blocks
 * only the list's host installs nothing. */
static int listed(int i) {
    shelf_app *now = sh.next; /* only the worker uses this table during an install */
    long code = 0;
    char *list = get(SH_LIST_URL, &code);
    int own, n = custom_sources(list, now, &own), r = n ? SH_MISSING : SH_NET;
    free(list);
    for (int k = 0; k < n; ++k)
        if (!now[k].dropped && !strcmp(now[k].repo, apps[i].repo)) r = SH_OK;
    return sh.cancel ? SH_CANCELLED : r;
}

/* Cancel lands during the download, else after the step it was pressed in; never once moving
 * starts. The zip is unpacked only when it is, as the card gives it back, of the size and SHA-256
 * GitHub recorded for the release's (Network Update's check of its tar). ponytail: a zip uploaded
 * before GitHub recorded digests (June 2025) has none and is checked by TLS and curl's length check
 * alone; unzip's CRCs are the only checks in a zip. */
static int install(int i) {
    char tag[32], url[256], part[96], path[96], want[65] = "", got[65];
    unsigned size = 0, total = 0, n = 0;
    long code = 0;
    int th = i >= TH_ROW, r = SH_OK;
    if (th) /* the zip its list line names (FORMAT.md): no API request, so no size or digest */
        snprintf(url, sizeof url, TH_GET "%s-%s/%s.zip", sh_id(i), shelf_themes[i - TH_ROW].version,
                 sh_id(i));
    else
        r = apps[i].dropped ? SH_MISSING : release(&apps[i], tag, url, &size, want);
    if (sh.cancel) return SH_CANCELLED;
    if (r) return r;
    system("rm -rf " STAGING); /* an interrupted install's, too */
    mkdir(SH_DIR, 0755), mkdir(STAGING, 0755), mkdir(SH_DIR "/apps", 0755);
    if ((r = room(size, &sh.need))) return r;
    staged(part, sizeof part, i, ".part");
    void *f = fopen(part, "wb");
    if (!f) return SH_CARD;
    sh.stage = 1;
    int err = fetch_on(0, url, f, 0, 0, &code, &sh.cancel, 0), bad = ferror(f);
    bad = fclose(f) || bad;
    r = sh.cancel ? SH_CANCELLED : bad ? SH_CARD : err ? SH_NET : code != 200 ? SH_MISSING : SH_OK;
    if (!r) sh.stage = 2;
    if (!r && *want)
        r = !netupdate_sha256(part, got, &n) ? SH_CARD
            : n != size || strcmp(got, want) ? SH_BAD
                                             : SH_OK;
    if (!r) r = shelf_list(i, &total);
    if (!r) r = room(total, &sh.need);
    if (!r) r = shelf_unpack(i);
    if (!r && sh.cancel) r = SH_CANCELLED;
    if (!r && th) { /* its folder whole, as unzip staged it */
        sh.stage = 3;
        snprintf(path, sizeof path, STAGING "/%s/Q2Pod/themes", sh_id(i));
        r = th_move(i, path);
    } else if (!r) {
        sh.stage = 3;
        addon_quit(apps[i].dir); /* a card app: its files closed first */
        app_file(path, sizeof path, apps[i].id, ".tag");
        r = shelf_place(i);
        char tmp[100];
        snprintf(tmp, sizeof tmp, "%s.tmp", path);
        if (!r && !blob_io(path, tmp, tag, strlen(tag), 1)) r = SH_CARD;
        if (!r) language_sync(); /* a language pack's update, copied for the next start */
    }
    system("rm -rf " STAGING);
    return r;
}

/* Setup's language pack (JOB_LANG): the list fetched and loaded into apps[], where install reads
 * its app, and the list's own entry under [Languages] installed. A user's own lines, past own
 * (custom_sources), never count. */
static int languages(void) {
    long code = 0;
    char *list = get(SH_LIST_URL, &code);
    int own, n = custom_sources(list, sh.next, &own), k = 0;
    free(list);
    while (k < own && !sh.next[k].lang) ++k;
    if (k == own) return n ? SH_MISSING : SH_NET;
    memcpy(apps, sh.next, sizeof apps), shelf_n = n, sh.app = k;
    return install(k);
}

static void *sh_worker(void *unused) {
    int i = sh.app, t = sh_find("themes");
    if (sh.job == JOB_CHECK) {
        /* the boot clock, CLOCK_BOOTTIME, counts Standby: a check's age is real time */
        if (check() && !sh.cancel) sh.checked = now_ms_on(7);
    } else if (sh.job == JOB_INSTALL) {
        int r = i < TH_ROW ? listed(i) : SH_OK; /* a theme's zip is its line's (install) */
        sh.result = r ? r : install(i);
    } else if (sh.job == JOB_LANG) {
        sh.result = languages();
    } else {
        if (i < TH_ROW) addon_quit(apps[i].dir); /* USB storage may take the card meanwhile */
        /* ponytail: read once; USB storage taking the card during the unlinks still says
         * removed */
        if (card_mounted()) {
            if (i >= TH_ROW) { /* the pick's copies first, if it is the pick */
                sh.note = theme_removing(sh_id(i));
                th_move(i, 0);
            } else {
                if (is(i, "rockbox") && t >= 0) shelf_remove(t); /* no themes without Rockbox */
                /* a language pack: English from the next start */
                language_removing(apps[i].dir);
                shelf_remove(i);
            }
        } else
            sh.result = SH_CARD; /* the bare mount point: nothing removed */
        system("sync");
    }
    sh.running = 0;
    return 0;
}

/* sh_tagged's state, else ST_UPDATE for a manual install; a theme's, th_state_in's on TH_DIR. */
static int sh_state(int i) {
    char path[96];
    if (i >= TH_ROW) return th_state_in(TH_DIR, i);
    int s = sh_tagged(&apps[i]);
    if (s >= 0) return s;
    if (*apps[i].bin) {
        snprintf(path, sizeof path, CARD "/%s", apps[i].bin);
        if (file_mode(path) == 0100000) return ST_UPDATE;
    }
    return ST_INSTALL;
}

/* Whether row i has a row: a theme always, Rockbox Themes only with Rockbox on the card, a dropped
 * app only while installed. */
static int sh_shown(int i) {
    return i >= TH_ROW || ((!is(i, "themes") || rockbox_available()) &&
                           (!apps[i].dropped || sh_tagged(&apps[i]) >= 0));
}

/* Whether row i offers Update. The tabs' counts and a check's toast count these, a manual
 * install's too (no tag, so its version is unknown), so the numbers are the rows'. */
static int sh_updatable(int i) { return sh_shown(i) && sh_state(i) == ST_UPDATE; }

/* Row i's place in sh.wait, else -1. */
static int sh_waits(int i) {
    for (int k = 0; k < sh.waiting; ++k)
        if (sh.wait[k] == i) return k;
    return -1;
}

/* The running job's stage, a download's percent into s (96 bytes). */
static const char *sh_stage(char *s) {
    static const char *const stages[] = { N_("Checking…"), N_("Downloading"), N_("Unpacking…"),
                                          N_("Installing…"), N_("Removing…") };
    if (sh.cancel) return tr("Cancelling…");
    if (sh.stage == 1 && sh.percent) return snprintf(s, 96, tr("Downloading %d%%"), sh.percent), s;
    return tr(stages[sh.stage]);
}

static void sh_text(int r) {
    int i = sh.map[r], armed = sh.armed == r + 1, app = i != ROW_CHECK && i != ROW_ALL,
        busy = (sh.job == JOB_INSTALL || sh.job == JOB_REMOVE) && sh.app == i,
        waits = app && sh_waits(i) >= 0;
    char s[96];
    const char *t = s;
    unsigned min =
        i == ROW_CHECK ? (unsigned)(now_ms_on(7) - sh.checked) / 60000 : 0; /* no __udivdi3 */
    if (i == ROW_CHECK && sh.job == JOB_CHECK)
        t = tr("Checking…");
    else if (i == ROW_CHECK && !shelf_n) /* with no list yet, the press loads it */
        t = tr("Connect to Wi-Fi to load the list");
    else if ((i == ROW_CHECK && !sh.checked) ||
             (i >= TH_ROW && !busy && !waits && !armed)) /* themes.list names no author */
        t = theme()->sep[0].n ? " " : "";
    else if (i == ROW_CHECK && !min) /* ponytail: said as the page is drawn, not each minute */
        t = tr("Checked just now");
    else if (i == ROW_CHECK)
        snprintf(s, sizeof s, min < 60 ? tr("Checked %u min ago") : tr("Checked %u h ago"),
                 min < 60 ? min : min / 60);
    else if (!app) /* Update All */
        snprintf(s, sizeof s, sh.updates == 1 ? tr("%d update") : tr("%d updates"), sh.updates);
    else if (busy)
        t = sh_stage(s);
    else if (waits)
        t = tr("Waiting…");
    else if (armed)
        t = tr("Press again to remove");
    else { /* its GitHub owner, as an app's developer: 39 bytes at most, as GitHub's names are */
        int k = (int)(strstr(apps[i].repo, "/") - apps[i].repo);
        snprintf(s, sizeof s, "%.*s", k < 39 ? k : 39, apps[i].repo);
    }
    widget_set_text_utf8(widget_get_child(sh.row[r], 1), t);
    if (app) store_state(sh.row[r], busy || armed || waits ? -1 : sh_state(i));
}

static void sh_rows(void);
static void sh_refresh(void) {
    for (int r = 0; sh.page && r < sh.rows; ++r) sh_text(r);
}

/* A check's toast: how many apps' rows offer Update (sh_updatable); with none, from Check for
 * Updates (manual), why it failed or that none have. */
static void sh_told(int manual, const char *failed) {
    char s[96];
    int n = 0;
    for (int i = 0; i < shelf_n; ++i) n += sh_updatable(i);
    if (n)
        snprintf(s, sizeof s, n == 1 ? tr("%d app can be updated") : tr("%d apps can be updated"),
                 n),
            toast(s);
    else if (manual && failed)
        toast(failed);
    else if (manual)
        toast(tr("All apps are up to date"));
}

static void sh_start(int job, int i);

/* The shelf indexes into out of app i's needed apps (its q2app's needs=) that are listed and not
 * installed, each once; how many, NEEDS_MAX at most. */
static int needs_missing(int i, int *out) {
    char path[96], raw[512], ids[NEEDS_MAX][16]; /* 16: addon.c's APP_ID */
    int n = 0;
    snprintf(path, sizeof path, CARD "/%s/q2app", apps[i].dir);
    if (!state_read(path, raw, sizeof raw)) return 0;
    for (int k = 0, found = needs_ids(raw, ids); k < found; ++k) {
        int j = sh_find(ids[k]), seen = 0;
        for (int m = 0; m < n; ++m) seen |= out[m] == j;
        if (j >= 0 && j != i && !seen && sh_shown(j) && sh_state(j) == ST_INSTALL) out[n++] = j;
    }
    return n;
}

/* The next app waiting (sh.wait), unless a job runs: the first that still offers Install or
 * Update, its row saying so at once. One that fails to start takes the rest with it. */
static void sh_next(void) {
    while (sh.waiting > 0 && !sh.job) {
        int i = sh.wait[0];
        memmove(sh.wait, sh.wait + 1, --sh.waiting * sizeof *sh.wait);
        if (!sh_shown(i) || sh_state(i) == ST_INSTALLED) continue; /* installed by now */
        sh_start(JOB_INSTALL, i);
        if (!sh.job) sh.waiting = 0;
        sh_refresh();
    }
}

/* Update All: every app on either tab whose row offers Update, after those already waiting and
 * not the one installing, then the first of them unless a job runs. */
static void sh_all(void) {
    for (int i = 0; i < shelf_n && sh.waiting < SH_MAX; ++i)
        if (sh_updatable(i) && sh_waits(i) < 0 && !(sh.job == JOB_INSTALL && sh.app == i))
            sh.wait[sh.waiting++] = i;
    sh_next();
}

static int sh_wait(const void *unused) {
    static const char *const said[] = {
        [SH_NET] = N_("Can't reach GitHub"),
        [SH_CARD] = N_("Can't write to the card"),
        [SH_MISSING] = N_("No update for this build"),
        [SH_BAD] = N_("The download is not a usable app"),
        [SH_CANCELLED] = N_("Download cancelled"),
        [SH_BUSY] = N_("GitHub is busy, try later"),
    };
    char s[192];
    if (sh.running) {
        if (sh.job != JOB_CHECK) reset_poweroptions_timer(1, 1, 0); /* standby, auto power-off */
        sh_refresh();
        return 8; /* RET_REPEAT */
    }
    /* A press's toast ("Stopped checking for updates", "Wait for the one in progress") runs this
     * timer in its 2 s loop, inside the press: the rows built again then would free the pressed row
     * under its own click, so the end waits until the press has returned. */
    if (sh.clicks) return 8;
    pthread_join(sh.thread, 0);
    int job = sh.job, r = sh.result, i = sh.app, manual = sh.manual;
    sh.job = 0;
    /* the language pack's: an install's end, apps[] the list's since (languages), so the rows and
     * the waiting indexes are made again; Setup builds its Language screen again */
    if (job == JOB_LANG) job = JOB_INSTALL, sh.rows = -1, sh.waiting = 0, setup_languages();
    /* a user's install that ended well queues the apps it needs, before the toasts below that a
     * press can run inside and clear it */
    if (job == JOB_INSTALL && r == SH_OK && !sh.chained && i < TH_ROW) {
        sh.queued = needs_missing(i, sh.queue);
        snprintf(sh.needer, sizeof sh.needer, "%s", apps[i].name);
    }
    if (job == JOB_INSTALL && (r == SH_NET || r == SH_BUSY || r == SH_CANCELLED))
        sh.queued = 0; /* no Wi-Fi, GitHub busy, or stopped: not a failure toast for each app left.
                        * ponytail: the apps left are installed from their rows */
    if (job == JOB_INSTALL && (r == SH_NET || r == SH_BUSY))
        sh.waiting = 0; /* those waiting would fail the same */
    sh.chained = 0;
    /* its files replaced or gone: an update that failed or was cancelled before it stopped its app
     * leaves it running, still tracked, and a remove cut off by USB storage leaves it marked to
     * start again with the card */
    if (r == SH_OK && (job == JOB_REMOVE || job == JOB_INSTALL) && i < TH_ROW)
        addon_forget(apps[i].dir);
    if (job == JOB_CHECK) /* the rows built again: the lists may have changed, and with them what
                           * sh.wait's indexes name (a check started during a toast between) */
        memcpy(apps, sh.next, sizeof apps), shelf_n = sh.n, sh.rows = -1, sh.waiting = 0, th_load();
    sh_rows();
    if (r == SH_OK && (job == JOB_REMOVE || job == JOB_INSTALL))
        addon_apps_sync(0, 0); /* Library's Apps row or page, if on top */
    /* an app that is running needs this one, installed after it started (a chained install, or the
     * user's install or update, whose stage 3 stopped the old one): the card is read again for its
     * slot, then it starts. ponytail: an app started less than ADDON_START_MS ago has no pid file
     * yet (addon_needed), so what it needs waits for its next start; the scan can shift the rows
     * of an open Network or Streaming page. */
    if (job == JOB_INSTALL && r == SH_OK && i < TH_ROW && addon_needed(apps[i].id))
        addon_scan(), addon_wake(apps[i].id);
    if (job == JOB_CHECK && !sh.cancel && sh.page &&
        window_manager_get_top_window(window_manager()) == sh.page) /* not left or covered */
        sh_told(manual, r ? tr(said[r]) : 0);
    else if (job == JOB_INSTALL && r == SH_SPACE)
        snprintf(s, sizeof s, tr("Needs %u MB more space"), sh.need), toast(s);
    else if ((job == JOB_INSTALL || job == JOB_REMOVE) && r)
        toast(tr(said[r]));
    else if (sh.note) /* the running theme's update or remove: applied by a restart */
        toast(tr(sh.note));
    else if (job == JOB_INSTALL && is(i, "themes"))
        toast(tr("Rockbox Themes are ready in Rockbox's Theme Settings"));
    else if (job == JOB_INSTALL) { /* addon_where's place, translated there; none: no row */
        const char *where = i >= TH_ROW ? tr("Appearance") : addon_where(apps[i].id);
        if (where)
            snprintf(s, sizeof s, tr("%s is ready in %s"), sh_name(i), where);
        else
            snprintf(s, sizeof s, tr("%s is ready"), sh_name(i));
        toast(s);
    } else if (job == JOB_REMOVE)
        snprintf(s, sizeof s, tr("%s removed"), sh_name(i)), toast(s);
    /* the next needed app, one at a time and whatever the last one's result (but SH_NET,
     * SH_BUSY and SH_CANCELLED, above); not if a press during a toast started a job (which also
     * cleared the queue, sh_start) */
    while (job == JOB_INSTALL && sh.queued > 0 && !sh.job) {
        int j = sh.queue[0];
        memmove(sh.queue, sh.queue + 1, --sh.queued * sizeof *sh.queue);
        if (sh_state(j) != ST_INSTALL) continue; /* installed by now */
        snprintf(s, sizeof s, tr("Also installing %s, which %s needs"), sh_name(j), sh.needer);
        toast(s);
        if (sh.job) break;
        sh.chained = 1;
        sh_start(JOB_INSTALL, j);
        if (!sh.job) sh.chained = 0; /* none started */
    }
    sh_next(); /* then those waiting */
    return 0;
}

static void sh_start(int job, int i) {
    if (!sh.chained) sh.queued = 0; /* a job of its own, not the chain's: nothing is waiting */
    sh.job = job, sh.app = i, sh.cancel = sh.percent = sh.result = sh.manual = 0, sh.running = 1;
    sh.stage = job == JOB_REMOVE ? 4 : 0, sh.note = 0;
    if (pthread_create(&sh.thread, 0, sh_worker, 0)) {
        sh.job = sh.running = 0;
        toast(tr("Can't start the download"));
    } else
        timer_add(sh_wait, (void *)0, 500);
}

/* Install and Update at once, or while a job runs after it (sh.wait: pressed again, it stops
 * waiting); Installed's Remove on a second press of the same row. Pressed again, the running
 * install cancels. Update All waits every update its turn (sh_all). Check for Updates checks now
 * (loading the list, with none yet), unless the last whole check is under SH_RECHECK_MS old: then
 * it says that check's count again. */
static int sh_click(void *ctx, event_t *event);

/* A press held for Smart Wi-Fi's link (need_link) by its app, ROW_CHECK for Check for Updates: made
 * again on that app's row, or dropped with the row gone (another tab, or the page closed). */
static int sh_held(void *ctx, event_t *unused) {
    for (int r = 0; r < sh.rows; ++r)
        if (sh.map[r] == (int)(long)ctx) return sh_click((void *)(long)r, 0);
    return 0;
}

static int sh_click(void *ctx, event_t *event) {
    int r = (int)(long)ctx, i = sh.map[r], armed = sh.armed == r + 1,
        app = i != ROW_CHECK && i != ROW_ALL, k = app ? sh_waits(i) : -1;
    ++sh.clicks; /* a count: a held press (sh_held) can run inside another's toast */
    sh.armed = 0;
    if (!sh.job) sh.queued = 0; /* a press of its own: the apps still to install are not wanted */
    if (i == ROW_CHECK && sh.job == JOB_CHECK) {
        sh.manual = 1; /* checking already, the opening check maybe: its end answers the press */
    } else if (sh.job == JOB_CHECK) { /* needs no answer: stopped, so the next press acts */
        sh.cancel = 1;
        toast(tr("Stopped checking for updates"));
    } else if (sh.job == JOB_INSTALL && sh.app == i) {
        if (sh.stage < 3) sh.cancel = 1, sh.queued = 0; /* not once moving */
    } else if (k >= 0) {                                /* waiting no more */
        memmove(sh.wait + k, sh.wait + k + 1, (--sh.waiting - k) * sizeof *sh.wait);
    } else if (!app && i != ROW_CHECK) {
        /* Update All: after the job running, else once Wi-Fi's link is up */
        if (sh.job || need_link(sh_held, (void *)(long)i)) sh_all();
    } else if (sh.job && app && sh.app != i && sh_state(i) != ST_INSTALLED && sh.waiting < SH_MAX) {
        sh.wait[sh.waiting++] = i; /* its turn when the jobs before it end */
    } else if (sh.job) {
        toast(tr("Wait for the one in progress"));
    } else if (app && sh_state(i) == ST_INSTALLED) {
        if (!armed)
            sh.armed = r + 1;
        else
            sh_start(JOB_REMOVE, i);
    } else if (!need_link(sh_held, (void *)(long)i)) {
        /* held for Smart Wi-Fi's link (a press while it waits takes its place), or none */
    } else if (i == ROW_CHECK && sh.checked && now_ms_on(7) - sh.checked < SH_RECHECK_MS)
        sh_told(1, 0);
    else if (i == ROW_CHECK)
        sh_start(JOB_CHECK, 0), sh.manual = 1;
    else if (is(i, "themes") && !rockbox_available())
        toast(tr("Install Rockbox first"));
    else
        sh_start(JOB_INSTALL, i);
    sh_refresh();
    --sh.clicks;
    return 0;
}

static int sh_closed(void *ctx, event_t *event) {
    sh.page = sh.strip = store_tabs(0, 0, 0, 0, 0), sh.rows = sh.armed = 0;
    return 0;
}

static const char *const sh_tabs[3] = { N_("Apps"), N_("Games"), N_("Themes") };

/* The rows: Check for Updates, Update All on Apps and Games while an app on either offers Update,
 * then the open tab's apps (sh_shown) or themes by name; built again when a job's end
 * or the tab changes which. The tabs' badges and Update All's count are counted here too: only a
 * job's end changes them. */
static void sh_rows(void) {
    int map[SH_MAX + 2] = { ROW_CHECK }, n = 1, updates[3] = { 0, 0, 0 };
    for (int i = 0; i < shelf_n; ++i) updates[(int)apps[i].game] += sh_updatable(i);
    for (int i = TH_ROW; i < TH_ROW + shelf_tn; ++i) updates[2] += sh_updatable(i);
    if ((sh.updates = updates[0] + updates[1]) && sh.tab != 2) map[n++] = ROW_ALL; /* not themes' */
    int first = n;
    for (int i = 0; i < shelf_n; ++i)
        if (sh_shown(i) && apps[i].game == sh.tab) map[n++] = i;
    for (int i = TH_ROW; sh.tab == 2 && i < TH_ROW + shelf_tn; ++i) map[n++] = i;
    for (int r = first; r < n; ++r) /* by name, as Library's Apps and Games are: an insertion */
        for (int k = r, i = map[r]; k > first && strcasecmp(sh_name(map[k - 1]), sh_name(i)) > 0;
             --k)
            map[k] = map[k - 1], map[k - 1] = i;
    if (sh.page && (n != sh.rows || memcmp(map, sh.map, sizeof map))) {
        memcpy(sh.map, map, sizeof map);
        sh.rows = 0;
        widget_t *view = page_list(sh.page, sh.page, 0, tr("App Store"), n, 64);
        sh.strip = store_tabs(sh.page, view, sh_tabs, 3, shelf_tab);
        for (int r = 0; r < n; ++r) {
            int i = map[r];
            /* sh_text writes the detail: a blank one, or a theme would centre the name over it */
            sh.row[r] = page_row_detail(view, r,
                                        i == ROW_CHECK ? tr("Check for Updates")
                                        : i == ROW_ALL ? tr("Update All")
                                                       : sh_name(i),
                                        theme()->sep[0].n ? " " : "", sh_click);
        }
        sh.rows = n;
    }
    store_tabs_set(sh.strip, sh.tab, updates);
    sh_refresh();
}

/* The open tab, 0 Apps, 1 Games or 2 Themes: the strip's tap, or Previous and Next (store_tabs_key
 * in app_store.c). */
void shelf_tab(int tab) {
    if (!sh.page || tab == sh.tab) return;
    sh.tab = tab, sh.armed = 0;
    sh_rows();
}

/* Setup's More Languages… (setup.c): with start, the language pack installed (languages) unless a
 * job is running; the job's stage while it runs (into s, 96 bytes), else 0. */
const char *shelf_languages(int start, char *s) {
    if (start && sh.job)
        toast(tr("Wait for the one in progress"));
    else if (start)
        sh_start(JOB_LANG, -1);
    return sh.job == JOB_LANG ? sh_stage(s) : 0;
}

/* A restart the user asks for (settings.c restart_confirm, language.c language_pick): 1, the user
 * told to wait, while a job other than a check runs, as the restart would cancel it (shelf_settle);
 * Setup's language pack too, before its list names its app. A check is only stopped. */
int shelf_hold_restart(void) {
    if (sh.job && sh.job != JOB_CHECK) return toast(tr("Wait until the App Store finishes")), 1;
    return 0;
}

#define SH_SETTLE_MS 30000 /* shelf_settle's wait at most, under the watchdog's WDT_MS */

/* A clean end (system.c ringnav_clean_end: power-off, any restart, a firmware update, a takeover):
 * the job cancelled and its worker waited for, so the end never lands while an install moves files
 * into place or writes its list and tag, or a remove deletes. Cancel ends a download at once, else
 * the step it is in, and never lands once moving starts: the job stops before placing or finishes.
 * Polled, not joined: the join is the UI thread's (sh_wait), which this may be. ponytail:
 * SH_SETTLE_MS a call, so a stalled job doesn't hold the end; one still placing then is cut. */
void shelf_settle(void) {
    sh.cancel = 1;
    for (int k = 0; sh.running && k < SH_SETTLE_MS / 100; ++k) usleep(100000);
}

/* The opening check, held for Smart Wi-Fi's link (smart_hold). */
static int sh_check(void *ctx, event_t *event) {
    if (!sh.job && get_wifisignal() > 0) sh_start(JOB_CHECK, 0), sh_refresh();
    return 0;
}

/* Library's App Store row. The card's last list, until a check fetches the list again: with Wi-Fi
 * when the last whole check is over SH_STALE_MS old (or none), a request per tagged app; while
 * Smart Wi-Fi brings the radio back, once its link is up. */
int shelf_open(void *ctx, event_t *event) {
    if (sh.page || !(sh.page = page_open("apps_page", sh_closed, page_keyup))) return 0;
    /* an erase can run from Configuration before it opens; a check and the language pack's job
     * load the list themselves */
    if (sh.job != JOB_CHECK && sh.job != JOB_LANG && !shelf_n) {
        unsigned n = 0;
        int own;
        char *list = read_all(SH_LIST, 1u << 16, &n);
        shelf_n = custom_sources(list, apps, &own);
        free(list);
    }
    if (!shelf_tn) th_load(); /* so no theme's job runs */
    sh_rows();
    if (!sh.job && (!sh.checked || now_ms_on(7) - sh.checked > SH_STALE_MS)) {
        if (get_wifisignal() > 0)
            sh_start(JOB_CHECK, 0), sh_refresh();
        else
            /* once Smart Wi-Fi's link is up; a row pressed while it waits takes its place and acts
             * on the list shown (an install fetches the list first), and the next open checks */
            smart_hold(sh_check, 0, "apps_page");
    }
    return 0;
}

/* Smart Wi-Fi (smart_wifi.c smart_needed): Network Update's download or an Apps job keeps the radio
 * on. */
int netupdate_busy(void) { return nu.state == NU_RUNNING || sh.job; }
#endif
