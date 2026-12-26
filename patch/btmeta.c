/* Bluetooth track information (docs/internals.md#bluetooth-track-information): the record q2mpris
 * (patch/mpris.c) sends to bluetoothd. The UI loop polls at most four times a second with
 * Bluetooth on, plus an immediate poll on track, link or privacy changes. It reads the same fields
 * as stock's send: the play status, g_play_id3_info's tags (the file's name for
 * an empty title), the queue place and the play time. A change, or a position away from the one
 * expected (a seek), writes the record whole. Between records q2mpris runs the clock on from the
 * record's CLOCK_MONOTONIC stamp.
 *
 * Both AVRCP paths read the same player. Apply Hide Track Info once, on the UI thread. */
#include "navigation.h"

#define RECORD "/tmp/q2-bt/nowplaying" /* S90play makes the folder (tools/build.py BOOT_HOOK) */
#define ID3_GENRE 0x604
#define SEEK_S 3 /* a position this far from the one expected is a seek */
#define FIELD 200

static struct {
    unsigned key, at;    /* fnv of the last record without its position, 0 none; when it went */
    int sec, playing;    /* the position it gave, and whether it was playing */
    unsigned seek_track; /* np_track() at a seek, 0 none */
    int seek_to, seek_pending, seek_paused;
    char device[16]; /* the last device's hide_key, "" to read its setting again */
    int hide;        /* that device's Hide Track Info for the record */
} bm;

/* Q2POD BTH and the connected device's address (as its volume's BTV), "" with none. */
void btmeta_key(char *key) {
    headset_volume_key(key);
    if (*key) key[2] = 'H';
}
static int hide_on(const char *key) { return config_value("Q2POD", key, 2, 0); }

/* Track and link callbacks can run during a long idle or just after a poll. Refresh on the next UI
 * pass even when the usual 250 ms has not elapsed. */
static int refresh;
void btmeta_refresh(void) {
    __atomic_store_n(&refresh, 1, __ATOMIC_RELEASE);
    loop_wake();
}

static void hide_sync(void) {
    char key[16];
    btmeta_key(key);
    if (!*key || !strcmp(key, bm.device)) return;
    memcpy(bm.device, key, sizeof key);
    bm.hide = hide_on(key);
}

static void hide_text(void *label, int on) { list_toggle(label, tr("Hide Track Info"), on); }
static int hide_click(void *label, event_t *event) {
    char key[16];
    btmeta_key(key);
    if (!*key || tk_strcmp(key, widget_get_prop_str(label, "name", "")))
        return 0; /* link changed */
    int on = !hide_on(key);
    if (write_int_config(on, "Q2POD", key)) {
        toast(tr("Could not save setting"));
        return 0;
    }
    *bm.device = 0;
    __atomic_store_n(&refresh, 1, __ATOMIC_RELEASE);
    hide_text(label, on);
    return 0;
}
/* Privacy applies to any connected device, including a phone the user declined. */
void btmeta_row(widget_t *view, const char *key) {
    widget_t *label = list_row(view, 0, 0, 0);
    widget_set_name(label, key);
    hide_text(label, hide_on(key));
    widget_on(P(label, W_PARENT), EVT_CLICK, hide_click, label);
}

/* Stock reports the old position until Play: a seek while paused gives its target until then, or
 * until another track. */
void btmeta_seek(int target) {
    bm.seek_track = np_track();
    bm.seek_paused = mclGetPlayStatus() == 3;
    bm.seek_to = target;
    bm.seek_pending = 1;
}

/* A tag as one line: control characters become spaces, and the bytes of no whole UTF-8 character,
 * the tag's own or a cut's, go: q2mpris refuses a record with any, and the receiver would keep the
 * song before. */
static void bm_field(char *out, const char *in) {
    unsigned n = 0;
    for (; in[n] && n < FIELD - 1; n++) out[n] = (unsigned char)in[n] < 32 ? ' ' : in[n];
    out[n] = 0;
    utf8_mend(out);
}

/* Each UI pass (playback_poll). */
void btmeta_poll(void) {
    static unsigned next;
    if (!(g_bluetoothflag || bt_linkstatus)) {
        bm.key = 0;
        bm.seek_pending = 0;
        return;
    }
    unsigned t = time_now_ms(), at, n;
    int refreshed = __atomic_exchange_n(&refresh, 0, __ATOMIC_ACQUIRE);
    if (!refreshed && (int)(t - next) < 0) return;
    next = t + 250;
    hide_sync();
    int status = mclGetPlayStatus(); /* 1 stopped, 2 playing, 3 paused */
    const char *id3 = (const char *)g_play_id3_info, *name = 0;
    void *r = queue_now(&at, &n);
    if (r) name = P(r, REC_NAME);
    char title[FIELD], artist[FIELD], album[FIELD], genre[FIELD];
    bm_field(title, id3[ID3_TITLE] || !name ? id3 + ID3_TITLE : name);
    bm_field(artist, id3 + ID3_ARTIST);
    bm_field(album, id3 + ID3_ALBUM);
    bm_field(genre, id3 + ID3_GENRE);
    int sec = 0, total = 0;
    if (player_playtime_and_length(&sec, &total) < 0 || status == 1) sec = total = 0;
    if (bm.seek_track && (status == 1 || np_track() != bm.seek_track)) {
        bm.seek_track = 0;
        bm.seek_pending = bm.seek_paused = 0;
    }
    if (status != 3) bm.seek_paused = 0;
    if (bm.seek_pending || bm.seek_paused) sec = bm.seek_to;
    unsigned place = playback_place(at) + 1;
    if (bm.hide) {
        memcpy(title, "Q2 Pod", sizeof "Q2 Pod");
        *artist = *album = *genre = 0;
        total = 0;
        place = 0;
    }
    char text[2048]; /* mpris.c RECORD_MAX: four fields and the numbers fit with room to spare */
    int k =
        tk_snprintf(text, sizeof text,
                    "status=%s\ntitle=%s\nartist=%s\nalbum=%s\ngenre=%s\nduration=%d\ntrack=%u\n",
                    status == 2   ? "Playing"
                    : status == 3 ? "Paused"
                                  : "Stopped",
                    title, artist, album, genre, total * 1000, place);
    unsigned key = fnv(FNV_SEED, (const unsigned char *)text);
    int expected = bm.sec + (bm.playing ? (int)((t - bm.at) / 1000) : 0);
    /* A quick skip between hidden songs can change only the clock. Keep the
     * old key invalid until the write succeeds, even inside the seek tolerance. */
    if (refreshed && sec < expected) bm.key = 0;
    if (key == bm.key && sec <= expected + SEEK_S && sec + SEEK_S >= expected && !bm.seek_pending)
        return;
    tk_snprintf(text + k, sizeof text - (unsigned)k, "position=%d\nnow=%u\n", sec * 1000,
                (unsigned)now_ms());
    if (__atomic_load_n(&refresh, __ATOMIC_ACQUIRE)) return; /* link changed during this pass */
    if (!blob_io(RECORD, RECORD ".tmp", text, strlen(text), 1)) return; /* again next pass */
    bm.key = key;
    bm.seek_pending = 0;
    bm.sec = sec;
    bm.at = t;
    bm.playing = status == 2;
}
