/* The saved places of long and spoken tracks, play counts, the scrobbling log, and the hand-over to
 * a card app that takes over the device. */
#include "navigation.h"
extern int stock_seek_time_trampoline(int);
extern int scrobble_append(const char *line, unsigned n);

#define RESUME_FILE "/mnt/data/ringnav-resume"
#define PLAYS_FILE "/mnt/data/ringnav-plays"
static int spots_dirty __attribute__((section(".scratch")));
static int plays_dirty __attribute__((section(".scratch")));

/* The saved places read in (blob_load; an earlier release's 32 read short), 0 while unread; fails
 * counts a save's failed reads. */
static int spots_load(unsigned *fails) {
    return st.spots_read ||
           (st.spots_read = blob_load(RESUME_FILE, st.spots, sizeof st.spots, fails));
}

/* key's saved place, 0 for none. */
int spot_at(unsigned key) {
    if (!spots_load(0)) return 0;
    for (int i = 0; i < RESUME_SLOTS; i++)
        if (st.spots[i].key == key) return st.spots[i].sec;
    return 0;
}

/* The play counts read in (blob_load), 0 while unread; fails counts a save's failed reads. */
int plays_load(unsigned *fails) {
    return st.plays_read ||
           (st.plays_read = blob_load(PLAYS_FILE, st.plays, sizeof st.plays, fails));
}

unsigned listen_key(void *r) { return listen_path(P(r, REC_PATH), I(r, REC_CUE_START)); }

/* Either end of a Private Session can fall before the first poll of a song or repeat.
 * Mark the playing listen now, leaving the next one to start its own count as usual. */
void private_listen(void) {
    unsigned at, n;
    void *r = queue_now(&at, &n);
    if (!r || mclGetPlayStatus() == 1) return;
    unsigned key = listen_key(r);
    int sec, total;
    if (key != st.ls_key || (player_playtime_and_length(&sec, &total) >= 0 && sec < 2))
        st.ls_sec = st.ls_heard = 0;
    st.ls_key = key;
    st.ls_done = st.ls_sent = 1;
}

/* Moves key's place to the front at sec, or forgets it near either end. 1 for a change. */
static int spot_update(unsigned key, int sec, int total) {
    if (!spots_load(&st.spots_fails)) return 0; /* never written over a ring not read */
    int i = 0, keep = sec >= RESUME_EDGE_S && sec < total - RESUME_EDGE_S;
    while (i < RESUME_SLOTS - 1 && st.spots[i].key != key) i++;
    /* nothing to do: already first at sec, or nothing kept to forget */
    if (keep ? !i && st.spots[0].key == key && st.spots[0].sec == sec : st.spots[i].key != key)
        return 0;
    if (keep) {
        for (; i > 0; i--) st.spots[i] = st.spots[i - 1]; /* the oldest falls off the end */
        st.spots[0].key = key;
        st.spots[0].sec = sec;
    } else {
        for (; i < RESUME_SLOTS - 1; i++) st.spots[i] = st.spots[i + 1];
        st.spots[i].key = 0;
    }
    spots_dirty = 1;
    return 1;
}

/* A failed save leaves the latest places or counts pending for Standby or a clean end. */
void ringnav_places_save(void) {
    if (spots_dirty && BLOB_IO(RESUME_FILE, st.spots, 1)) spots_dirty = 0;
    if (plays_dirty && BLOB_IO(PLAYS_FILE, st.plays, 1)) plays_dirty = 0;
}

static void spot_keep(unsigned key, int sec, int total) {
    if (spot_update(key, sec, total)) ringnav_places_save();
}

/* A card app's place in a song on the card (addon.c places_read), kept as if it had played there:
 * the song starts there, as from its own place. Under RESUME_EDGE_S, 0 among them, it forgets the
 * song's place. A song playing keeps its own: its next save puts it back. */
int ringnav_place(const char *path, int sec) {
    return spot_update(fnv(FNV_SEED, (const unsigned char *)path), sec, 0x7fffffff);
}

/* Counts key's play and moves it first, so among equal counts the least recently played is the
 * one replaced when no slot is free; never one of the PLAYS_FRESH counted last, so a song played
 * once keeps its count until a second play can come. */
_Static_assert(PLAYS_FRESH < PLAYS_SLOTS, "a full table has a slot to replace");
static void play_count(void *r, unsigned key) {
    if (!plays_load(&st.plays_fails)) return; /* never written over counts not read */
    int i = PLAYS_FRESH;
    for (int j = 0; j < PLAYS_SLOTS && st.plays[i].key != key; j++)
        if (st.plays[j].key == key || (j >= PLAYS_FRESH && st.plays[j].n <= st.plays[i].n)) i = j;
    unsigned evicted = st.plays[i].key;
    mp_counted(r, key, evicted != key ? evicted : 0);
    unsigned n = st.plays[i].key == key ? st.plays[i].n + 1 : 1;
    for (; i > 0; i--) st.plays[i] = st.plays[i - 1];
    st.plays[0].key = key;
    st.plays[0].n = n;
    plays_dirty = 1;
    ringnav_places_save();
}

/* Scrobbling (docs/internals.md#scrobbling): a Rockbox-style AudioScrobbler 1.1 log on the card,
 * for a desktop uploader or Upload Scrobbles (scrobble.c). Artist, album and title
 * are the player's parsed tags when it has parsed this track (now_tag), or with scrobble.ini's
 * ALBUM_ARTIST the song's album artist when it has one (parsed too: folder queues' records have
 * none); untagged (artist-less) tracks are skipped, as scrobblers reject them. */
char *scrobble_tag(char *o, char *end, const char *s) {
    for (; s && *s && o < end - 1; s++) *o++ = *s == '\t' || *s == '\n' || *s == '\r' ? ' ' : *s;
    *o++ = '\t';
    return o;
}
/* scrobble_tag for a name, made UTF-8 as the log is (utf8_mend): a tag stock cut inside a character
 * (it keeps 255 bytes), or one this line's room cuts, ends on the character before. */
static char *scrobble_name(char *o, char *end, const char *s) {
    char *at = o;
    o = scrobble_tag(o, end, s);
    o[-1] = 0; /* its tab */
    utf8_mend(at);
    o = at + strlen(at);
    *o++ = '\t';
    return o;
}

static void scrobble(void *r, int total, int heard) {
    const char *artist = now_tag(r, REC_ARTIST), *album_artist = now_tag(r, REC_ALBUM_ARTIST);
    if (!album_artist || !*album_artist)
        album_artist = P(r, REC_ALBUM_ARTIST); /* CUE: none parsed */
    if (album_artist && *album_artist && scrobble_flag("ALBUM_ARTIST")) artist = album_artist;
    if (!artist || !*artist) return;
    long long now = wall_time();
    if (now < CLOCK_SET) return; /* clock never set: Last.fm would reject the time */
    if (!addon_scrobbles(P(r, REC_PATH))) return; /* its card app's q2app says scrobble=0 */
    char line[800], name[512], *end = line + sizeof line - 48, *o = line; /* 48: the numbers */
    const char *title = now_tag(r, REC_TITLE);
    if (!title || !*title || !strcmp(title, "(null)")) title = track_name(name, sizeof name, r);
    o = scrobble_name(o, end, artist);
    o = scrobble_name(o, end, now_tag(r, REC_ALBUM));
    o = scrobble_name(o, end, title);
    if (I(r, REC_TRACK) > 0) o += tk_snprintf(o, 12, "%d", I(r, REC_TRACK));
    o += tk_snprintf(o, (unsigned)(line + sizeof line - o), "\t%d\tL\t%u\t\n", total,
                     (unsigned)(now - heard));
    if (scrobble_append(line, (unsigned)(o - line))) scrobble_listened();
}

/* The polled track's place at sec, its file's seconds. A CUE track becomes the book's place only
 * past its own first RESUME_EDGE_S; only the last one (no CUE end) knows the file's end, where the
 * book is finished and forgotten. */
static void spot_save(int sec) {
    if (!(st.rs_cue || st.rs_end) || sec >= RESUME_EDGE_S)
        spot_keep(st.rs_file, st.rs_cue + sec, st.rs_end ? 0x7fffffff : st.rs_cue + st.rs_total);
}

/* The final battery warning can come between the ordinary minute saves. Do not replace
 * an outstanding resume seek or file a new song's second against the previous song. */
void resume_checkpoint(void) {
    if (!st.rs_long || st.rs_pending) return;
    unsigned at, n;
    int sec, total;
    void *r = queue_now(&at, &n);
    if (!r || listen_key(r) != st.rs_key || I(r, REC_CUE_END) != st.rs_end) return;
    if (player_playtime_and_length(&sec, &total) >= 0 && total > 0)
        spot_save(sec);
    else if (mclGetPlayStatus() == 1)
        spot_save(st.rs_sec);
}

/* Would starting the polled track again lose a place worth keeping? spot_keep keeps none near
 * either end, and spot_save leaves a CUE book's place alone at a chapter's start. */
int resume_held(void) {
    int sec, total;
    if (!st.rs_long || st.rs_cue || st.rs_end) return 0;
    if (player_playtime_and_length(&sec, &total) < 0) sec = st.rs_sec; /* stopped: where it was */
    return sec >= RESUME_EDGE_S && sec < st.rs_total - RESUME_EDGE_S;
}

/* The whole file and its first CUE track share a listen_key. Only the track has an end. */
void resume_when_playing(unsigned key, int end, int sec) {
    st.rs_go = sec;
    st.rs_go_key = key;
    st.rs_go_end = end;
    st.rs_go_at = (unsigned)time_now_ms();
}

/* A load of the file playing, from another list: back to this second once it starts over. */
void resume_return(void) {
    int sec, total;
    if (player_playtime_and_length(&sec, &total) < 0) sec = st.rs_sec;
    resume_when_playing(st.rs_key, st.rs_end, sec);
}

/* A confirmed restart: a stop before it doesn't send it back to the place. */
void resume_restart(void) { st.rs_stopped = 0; }

/* The file may have changed since the place was saved. Only its own end has a margin:
 * the last seconds before another chapter are still playable. */
static int resume_target(int sec, int total) {
    int limit = st.rs_end ? total : total - RESUME_EDGE_S;
    return sec > 0 && sec < limit ? sec : 0;
}

/* Once a second from the UI loop: a long track saves its place and, when it starts playing near
 * its beginning, jumps to the saved one. A spoken CUE track saves its file's place but jumps only
 * when a Resume row (book_place) started it. A track change waits a poll, so the previous track's
 * time never counts for the new one. */
void resume_poll(void) {
    unsigned now = (unsigned)time_now_ms(), at, n;
    if (now - st.rs_at < 1000) return;
    st.rs_at = now;
    int sec = 0, total = 0;
    void *r = queue_now(&at, &n);
    if (!r || player_playtime_and_length(&sec, &total) < 0 || total <= 0) {
        /* a stop (not a load's or seek's -1) saves where it stopped, as a track change does: a
         * track that ends its queue is forgotten there, not left at its last minute's save */
        if (mclGetPlayStatus() == 1) {
            st.ch_key = 0; /* a chapter picked since the last poll: the next start is no pick */
            if (st.rs_long && !st.rs_stopped) {
                st.rs_stopped = 1;
                if (!st.rs_pending) spot_save(st.rs_sec);
            }
        }
        return;
    }
    unsigned key = listen_key(r);                   /* a CUE image's tracks share one path */
    if (now - st.rs_go_at > 8000) st.rs_go_key = 0; /* a Resume row's chapter never came */
    if (key != st.rs_key || I(r, REC_CUE_END) != st.rs_end) {
        if (st.rs_long && !st.rs_pending) spot_save(st.rs_sec);
        /* Even a spoken track ends a listen. Keep a private mark already on the new song. */
        if (key != st.ls_key) st.ls_key = 0;
        st.rs_key = key;
        st.rs_end = I(r, REC_CUE_END);
        st.rs_long = st.rs_stopped = 0;
        st.rs_settle = 1;
        return;
    }
    if (st.rs_settle) {
        st.rs_settle = 0;
        st.rs_spoken = spoken(P(r, REC_PATH));
        st.rs_file = fnv(FNV_SEED, P(r, REC_PATH));
        st.rs_cue = I(r, REC_CUE_START);
        int book = st.rs_cue || st.rs_end; /* music CUE images are left alone */
        int min = resume_min();            /* Q2POD RESUMEMIN, 0 for Off */
        st.rs_long = book ? st.rs_spoken : (min && total >= min * 60) || st.rs_spoken;
        if (st.rs_long && !spots_load(0))
            st.rs_long = 0; /* ring unread: no jump, no save over it */
        int saved = st.rs_long ? spot_at(st.rs_file) : 0; /* reads the ring spot_keep writes */
        st.rs_pending = book ? 0 : saved;
        if (playback_resumed(r)) st.rs_pending = 0;
        st.rs_sec = st.rs_saved = sec;
        st.rs_still = 0;
    }
    /* Started again after a stop, as a list pick or Play does: back to the place it stopped at. */
    if (st.rs_stopped) {
        st.rs_stopped = 0;
        if (st.rs_long && !st.rs_cue && !st.rs_end && sec < RESUME_START_S &&
            st.rs_sec >= RESUME_EDGE_S && st.rs_sec < st.rs_total - RESUME_EDGE_S)
            st.rs_pending = st.rs_sec;
    }
    /* The reported length can settle while waiting for Play. */
    st.rs_pending = resume_target(st.rs_pending, total);
    if (st.ch_key == key && st.ch_end == st.rs_end) st.rs_pending = 0;
    st.ch_key = 0; /* once: a later start of the file still goes to its place */
    /* A listen: half the track or LISTEN_MAX_S heard, seeks and pauses aside; a repeat starts over.
     * It scrobbles then too, or with [SCROBBLE] PERCENT once that share of it is heard (of all but
     * its last 2 s, which a poll a second apart may not see). */
    if (!st.rs_pending && !st.rs_spoken) {
        /* A short repeat can wrap before a poll sees more than LISTEN_MIN_S. */
        int wrap = total > LISTEN_MIN_S && st.ls_sec >= total - 2;
        if (key != st.ls_key || (sec < 2 && (st.ls_sec > LISTEN_MIN_S || wrap))) {
            st.ls_key = key;
            st.ls_sec = sec;
            st.ls_heard = st.ls_done = st.ls_sent = 0;
            int pct = scrobble_value("PERCENT");
            st.ls_pct = pct >= 1 && pct <= 100 ? pct : 0;
        }
        int d = sec - st.ls_sec;
        /* Keep the whole listen out of Most Played and the log, even after switching off. */
        if (st.private_session) st.ls_done = st.ls_sent = 1;
        if (d > 0 && d <= 2) st.ls_heard += d;
        st.ls_sec = sec;
        int listen = total / 2 < LISTEN_MAX_S ? total / 2 : LISTEN_MAX_S;
        if (!st.ls_done && total > LISTEN_MIN_S && st.ls_heard >= listen) {
            st.ls_done = 1;
            play_count(r, key);
        }
        if (!st.ls_sent && total > LISTEN_MIN_S &&
            st.ls_heard >= (st.ls_pct ? (total - 2) * st.ls_pct / 100 : listen)) {
            st.ls_sent = 1;
            scrobble(r, total, st.ls_heard);
        }
    }
    if (!st.rs_long) return;
    st.rs_total = total;
    if (key == st.rs_go_key && st.rs_end == st.rs_go_end) {
        if (sec < 1 || sec >= RESUME_START_S) return; /* the old position until it starts */
        st.rs_go_key = 0;
        st.rs_pending = resume_target(st.rs_go, total);
    }
    if (st.rs_pending) {
        if (sec < 1) return; /* not playing yet: a paused boot resume waits for Play */
        if (sec < RESUME_START_S) {
            /* blocks the UI up to 2 s, as Scrub's commit; past the hook: nobody pressed, no wait */
            xfade_resumed();
            stock_seek_time_trampoline(st.rs_pending);
            sec = st.rs_pending;
        }
        st.rs_pending = 0;
        st.rs_sec = st.rs_saved = sec;
        return;
    }
    st.rs_still = sec == st.rs_sec ? st.rs_still + 1 : 0;
    st.rs_sec = sec;
    int moved = sec - st.rs_saved;
    if (moved && (st.rs_still >= 2 || moved >= RESUME_SAVE_S || moved <= -RESUME_SAVE_S)) {
        st.rs_saved = sec;
        spot_save(sec);
    }
}

/* A takeover app's row (addon.c takeover, docs/boot.md#apps-that-take-over-the-device), its id in
 * S90play's flag: demo ends for the app. demo cannot start it itself: such an app needs the
 * screen, the keys and ALSA. So demo ends; S90play sees the flag, runs the app and starts demo
 * again when it exits. Bluetooth's daemons are not demo's children and keep the headphones
 * connected, so the app finds them and plays there. The queue is saved as power-off saves it,
 * charging is handed back as at boot, the watchdog (checkappprocess.sh, which reboots once demo is
 * gone) and hciplayer (which holds the DAC's PCM) are stopped, and demo is killed outright, so no
 * exit handler can hang it. */
void ringnav_hand_over(void) {
    int quiet_bt = bt_handover_route(); /* latch the output before stopping its producer */
    playback_save();
    save_memoryplay_info();
    player_stop();
    station_stop();
    addon_stop();  /* the card apps' loops run on past demo: each asked to end */
    airplay_end(); /* before the maximum volume limit is read: a speaker's turn lifts it */
    bt_handover_quiet(quiet_bt);
    if (st.charge_held) switch_charge_enable(1);
    /* An app's software mixer would be capped by the headset's absolute volume, left at the Q2's:
     * open it to the maximum volume limit. Demo syncs it back on return. */
    if (pod_value(POD_BT_LINK) && g_bluetoothflag && bt_linkstatus && !headset_phone_link() &&
        (unsigned)btctl_transport_get_volume() <= 127)
        btctl_transport_set_volume(((g_maxvolume < 100 ? g_maxvolume : 100) * 127 + 50) / 100);
    ringnav_clean_end(); /* the watchdog would outlive demo's kill; nothing to report */
    system("killall checkappprocess.sh; killall -9 hciplayer; sync; kill -9 $PPID");
}
