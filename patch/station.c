/* The station player (docs/internals.md#station-player): a source app's list of stations (URL
 * mode: its .play naming /tmp/q2-<id>.stations, addon.c stream_poll) plays in q2video -r
 * (video.c), which writes the stream's tags to STATION_STATE and takes keys on STATION_SOCK. While
 * it plays it holds the standby timers and the DAC, and it hands the output over with local
 * music and a source app's own sound both ways. Its Now Playing is the sources' page
 * (source.c), which reads it as a status file (station_now); the heart goes to the app's fav.log,
 * as a URL queue's does (addon_fav). */
#include "navigation.h"

#define STATION_STATE "/tmp/q2station.state" /* video.c's */
#define STATION_SOCK "/tmp/q2station.sock"
#define STATION_MAX 200              /* stations a list holds */
#define STATION_FILE_MAX (256 << 10) /* a list's file read at most */
#define STATION_URL 512              /* a station's URL's bytes, its NUL included */
#define STATION_NAME 256             /* and its name's */
#define STATION_POLL_MS 500
#define STATION_QUIT_MS 1500       /* q2video's own exit, before it is killed */
#define Q2VIDEO "/usr/bin/q2video" /* patch/video.c */

/* A list's text, cut into strings in place; name and url are offsets into it. */
typedef struct {
    char *buf;
    int n;
    unsigned name[STATION_MAX], url[STATION_MAX];
} list_t;

/* The player; kept for the life of demo. active: a station was the last thing played, so the
 * media keys are its, stopped or not; wait: its station starts once Smart Wi-Fi's link is up. */
static struct {
    int pid, sock, active, at, wait;
    unsigned polled, volume; /* volume: g_volume + 1 as q2video last had it */
    list_t list;             /* the app's list, which the side buttons step through */
    char state[12], title[256], codec[16], bitrate[16],
        error[64];            /* error: q2video's ALSA reason */
    unsigned long long since; /* q2video's at=: when the sound started, 0 before */
    unsigned serial;          /* bumped by each start and heart: headset.c's session, the heart */
    char id[16], name[32];    /* the app whose list plays */
    unsigned char fav[STATION_MAX]; /* each station's heart as tapped since its list came */
} stn __attribute__((section(".scratch")));

/* The line at s cut off; returns the next one's start. */
static char *line(char *s) {
    while (*s && *s != '\n' && *s != '\r') ++s;
    if (*s) *s++ = 0;
    return s;
}

static void list_free(list_t *l) {
    free(l->buf);
    memset(l, 0, sizeof *l);
}

static const char *name_of(const list_t *l, int i) { return l->buf + l->name[i]; }
static const char *url_of(const list_t *l, int i) { return l->buf + l->url[i]; }

/* A station's url in q2video -r on output_device, else on the headphone DAC's plughw:0,0 (the only
 * card), readied first: its pid, 0 when it did not start. */
static int start(const char *url) {
    char vol[5];
    const char *out = output_device(vol);
    player_off();         /* hciplayer holds the PCM even paused, and after a queue's end */
    if (!out) dac_take(); /* without it the PCM takes the sound and the jack stays silent */
    int pid = fork();
    if (!pid) {
        child_oom_first();
        app_secrets(); /* q2video's ffmpeg is APP_UID's (video.c) */
        const char *dev = out ? out : "plughw:0,0", *v = out ? vol : (char *)0;
        execl(Q2VIDEO, Q2VIDEO, "-r", dev, url, v, (char *)0);
        child_exit(127);
    }
    return pid > 0 ? pid : 0;
}

/* q2video quit, and killed if it does not go within STATION_QUIT_MS. The media keys stay the
 * station's. */
static void halt(void) {
    stn.wait = 0;
    if (!stn.pid) return;
    int status, done;
    unsigned begun = time_now_ms();
    dgram_send(&stn.sock, STATION_SOCK, "q", 1);
    while (!(done = waitpid(stn.pid, &status, 1)) && time_now_ms() - begun < STATION_QUIT_MS)
        sleep_ms(20);
    if (!done) {
        chapter_kill(stn.pid, 9);
        waitpid(stn.pid, &status, 0);
    }
    stn.pid = 0;
    unlink(STATION_STATE);
    tk_snprintf(stn.state, sizeof stn.state, "stopped");
}

/* Local music, a source app's sound or a game takes the output: the station stops, and
 * the keys are theirs. */
void station_stop(void) {
    halt();
    stn.active = 0;
}

/* The stream can outlive its card. Only a new list can name an app on the next card. */
void station_card_away(void) { *stn.id = 0; }

/* The list's station i (round the ends): q2video started on the output in use, after a source
 * app lets go. */
static void play(int i) {
    headset_manual();
    int n = stn.list.n;
    if (!n) return;
    stn.at = (i % n + n) % n;
    halt();
    media_yield();
    /* Smart Wi-Fi bringing the radio back: station_poll starts the station once the link is up,
     * and the local track stops now, as start would stop it */
    if ((stn.wait = smart_wifi_wait())) player_stop();
    stn.pid = stn.wait ? 0 : start(url_of(&stn.list, stn.at));
    stn.active = 1;
    stn.volume = headset_gain() + 1u;
    stn.since = 0;
    stn.title[0] = stn.codec[0] = stn.bitrate[0] = stn.error[0] = 0;
    ++stn.serial;
    tk_snprintf(stn.state, sizeof stn.state, stn.pid || stn.wait ? "connecting" : "error");
}

/* ringnav_sleep, every UI loop pass: nothing while no station plays; then, paced to
 * STATION_POLL_MS, its state and its end. While it runs, standby and auto power-off (not the
 * screen) are held, the DAC kept on, and the volume passed on for Bluetooth's and USB's soft
 * volume. */
void station_poll(void) {
    unsigned now = time_now_ms();
    if ((!stn.pid && !stn.wait) || now - stn.polled < STATION_POLL_MS) return;
    stn.polled = now;
    if (stn.wait) { /* Smart Wi-Fi's link (smart_wifi_wait), or SMART_CONNECT_MS without it */
        if (smart_wifi_wait()) return;
        stn.wait = 0;
        if (!(stn.pid = start(url_of(&stn.list, stn.at))))
            tk_snprintf(stn.state, sizeof stn.state, "error");
        return;
    }
    int status, ended = waitpid(stn.pid, &status, 1) != 0;
    char raw[512]; /* behind a '\n', as field() reads */
    if (state_read(STATION_STATE, raw, sizeof raw)) {
        field(raw, "state", stn.state, sizeof stn.state);
        field(raw, "codec", stn.codec, sizeof stn.codec);
        field(raw, "bitrate", stn.bitrate, sizeof stn.bitrate);
        field(raw, "error", stn.error, sizeof stn.error);
        stn.since = number(raw, "at");
        /* last: a title as the station sent it, Latin-1 or GBK too, grows as UTF-8 and may cut
         * what follows it */
        ringnav_cue_text(raw, "utf-8", "gbk");
        field(raw, "title", stn.title, sizeof stn.title);
    }
    if (ended) {
        stn.pid = 0;
        if (tk_strcmp(stn.state, "error")) tk_snprintf(stn.state, sizeof stn.state, "stopped");
        return;
    }
    reset_poweroptions_timer(1, 1, 0);
    if (I(g_dacoff_time, 0) > 0) I(g_dacoff_time, 0) = 0;
    unsigned volume = headset_gain();
    if (stn.volume != volume + 1) {
        char v[2] = { 'v', (char)volume };
        /* A socket not yet bound or already full gets the latest volume next poll. */
        if (dgram_send(&stn.sock, STATION_SOCK, v, 2) == 2) stn.volume = volume + 1;
    }
}

/* media_key, any page: while a station was the last thing played, Play/Pause stops or restarts it
 * and the side buttons step through its list. */
int station_media(unsigned key) {
    if (!stn.active || (key != KEY_PLAY && key != KEY_FWD_BTN && key != KEY_BACK_BTN)) return 0;
    headset_manual();
    if (key == KEY_PLAY && (stn.pid || stn.wait))
        halt();
    else
        play(stn.at + (key == KEY_FWD_BTN) - (key == KEY_BACK_BTN));
    return 1;
}

/* The heart tapped on Now Playing (source.c): the station's URL to its app's fav.log as a URL
 * queue's item (addon_fav: "item", 1 now a favourite, 0 not), and its heart flipped. -1 with no
 * station; 0 when the card didn't take it, the heart as it was. */
int station_fav(void) {
    if (!stn.active || !stn.list.n) return -1;
    const char *url = url_of(&stn.list, stn.at);
    int on = !station_faved();
    if (!*stn.id || !addon_fav(stn.id, "item", url, on)) return 0;
    for (int i = 0; i < stn.list.n; ++i)
        if (!strcmp(url, url_of(&stn.list, i))) stn.fav[i] = (unsigned char)on;
    ++stn.serial;
    return 1;
}

/* The heart as the station's last tap left it, before one as its line in the list said (the app's
 * fav field; docs/internals.md#station-player). */
int station_faved(void) {
    if (!stn.active || !stn.list.n) return 0;
    const char *url = url_of(&stn.list, stn.at);
    for (int i = 0; i < stn.list.n; ++i)
        if (stn.fav[i] && !strcmp(url, url_of(&stn.list, i))) return 1;
    return 0;
}

/* Now Playing (source.c) while a station has the keys: the station as a source's status file in
 * raw (n bytes), its StreamTitle as artist - song, the stream's codec and bitrate or, in codec's
 * place, why it doesn't play; *at when its sound started. The name of the app whose list plays; 0
 * while no station has the keys. */
const char *station_now(char *raw, unsigned n, unsigned long long *at) {
    if (!stn.active) return 0;
    char artist[256], t[128]; /* t: a translated "Can't play: %s" and q2video's reason */
    const char *dash = strstr(stn.title, " - "), *song = dash ? dash + 3 : stn.title;
    unsigned a = dash ? (unsigned)(dash - stn.title) : 0;
    memcpy(artist, stn.title, a);
    artist[a] = 0;
    /* Stopped, an error or connecting, into t; live while the stream plays. */
    int live = (stn.pid || stn.wait) && stn.since;
    if (!stn.pid && !stn.wait)
        tk_snprintf(t, sizeof t,
                    tk_strcmp(stn.state, "error") ? tr("Stopped")
                    : stn.error[0]                ? tr("Can't play: %s")
                                                  : tr("Can't play this station"),
                    stn.error);
    else if (!live)
        tk_snprintf(t, sizeof t, "%s", tr("Connecting…"));
    tk_snprintf(raw, n, "\nstate=%s\ntitle=%s\nartist=%s\nalbum=%s\ncodec=%s\nbitrate=%s\n",
                live ? "playing" : "paused", stn.list.n ? name_of(&stn.list, stn.at) : "", artist,
                song, live ? stn.codec : t, live ? stn.bitrate : "");
    *at = stn.since;
    return stn.name;
}

/* Now Playing's art for a station in the flat themes: Streaming's row icon for a stream, never
 * scaled up. Classic's slanted box keeps the page's placeholder. */
const char *station_art(void) { return "stream_radio"; }

/* A source app's URL mode (docs/internals.md#now-playing-sources), the file its .play names
 * (addon.c stream_poll), from app id named name: "#Q2STATIONS/1", "\tstart=<i>" optional, then a
 * station a line, "url\tname\tfav", fav "1" for a station the app has as a favourite, its heart's
 * start; later fields passed over. A URL that isn't http(s) or is
 * STATION_URL bytes or more is no station; a name is cut on a character's start to under
 * STATION_NAME bytes, and none shows its URL. start counts the stations kept, out of range the
 * first. Whether one plays: else nothing changed. */
int stations_play(const char *path, const char *id, const char *name) {
    list_t l = { 0 };
    unsigned char favs[STATION_MAX] = { 0 };
    char *raw = calloc(STATION_FILE_MAX + 1, 1), *next, *end;
    void *f = raw ? fopen(path, "rb") : 0;
    unsigned got = f ? fread(raw, 1, STATION_FILE_MAX, f) : 0, at = 0;
    if (f) fclose(f);
    if (got == STATION_FILE_MAX) { /* a cut last line goes */
        for (end = raw + got; end > raw && end[-1] != '\n' && end[-1] != '\r'; --end) {}
        *end = 0;
    }
    if (!raw || strncmp(raw, "#Q2STATIONS/1", 13) ||
        (raw[13] && raw[13] != '\t' && raw[13] != '\r' && raw[13] != '\n') ||
        !(l.buf = calloc(got + 2, 1)))
        return free(raw), 0;
    next = line(raw);
    char *first = strstr(raw, "\tstart=");
    long want = first ? strtol(first + 7, 0, 10) : 0;
    for (char *s = next; *s && l.n < STATION_MAX; s = next) {
        next = line(s);
        char *label = strstr(s, "\t"), *more, *fav = 0;
        if (label) *label++ = 0;
        if (label && (more = strstr(label, "\t"))) *more = 0, fav = more + 1;
        unsigned u = strlen(s), k = label ? strlen(label) : 0;
        if (u >= STATION_URL || (strncmp(s, "http://", 7) && strncmp(s, "https://", 8))) continue;
        if (k >= STATION_NAME)
            for (k = STATION_NAME - 1; k && ((unsigned char)label[k] & 0xc0) == 0x80; --k) {}
        memcpy(l.buf + (l.url[l.n] = at), s, u), at += u + 1;
        l.name[l.n] = k ? at : l.url[l.n];
        if (k) memcpy(l.buf + at, label, k), at += k + 1;
        favs[l.n] = fav && fav[0] == '1' && (!fav[1] || fav[1] == '\t');
        ++l.n;
    }
    free(raw);
    if (!l.n) return list_free(&l), 0;
    list_free(&stn.list);
    stn.list = l;
    memcpy(stn.fav, favs, sizeof stn.fav);
    tk_snprintf(stn.id, sizeof stn.id, "%s", id);
    tk_snprintf(stn.name, sizeof stn.name, "%s", name);
    play(want >= 0 && want < l.n ? (int)want : 0);
    return 1;
}

int station_status(void) { return stn.active ? (stn.pid || stn.wait ? 2 : 3) : 0; }
unsigned station_session(void) { return stn.serial; }
void station_set_playing(int playing) {
    if (!stn.active) return;
    if (!playing)
        halt();
    else if (!stn.pid && !stn.wait)
        play(stn.at);
}
