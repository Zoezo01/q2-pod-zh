#ifndef Q2_PLAYBACK_H
#define Q2_PLAYBACK_H
/* A local queue's play type: a folder's (1) or the library's (0xf...). A DLNA controller or an
 * online queue (0xf1, 0xf2) keeps stock's way. */
static inline int local_class(int cls) { return cls == 1 || (cls & 0xf000) == 0xf000; }
int playback_option(int kind); /* 0 shuffle, 1 repeat, 2 grouping */
int playback_shown(int kind);  /* 0 or 1 as it plays, stock's Play Mode too */
unsigned rand_below(unsigned n);
int playback_set(int kind, int value);
int playback_set_shown(int kind, int value); /* keep the other setting from playback_shown */
int playback_groups(void *all, int folder);
int playback_unshuffle(void);   /* the stock mode Shuffle Songs replaces */
int playback_shuffle(int mode); /* the queue as Shuffle Songs, Repeat All; the next restores mode */
int playback_listable(void);    /* playnext: give stock Shuffle an order for playback_move */
unsigned playback_place(unsigned at); /* "X of N": at's place in a shuffle's order, else at */
unsigned playback_played(unsigned *out, unsigned max); /* View Queue: played, oldest first */
int playback_held(void);          /* the Shuffle button's next, read only; else -1 */
int playback_stock_shuffle(void); /* the Shuffle button's play: stock Shuffle, a local queue */
int playback_group_skip(int forward);
int playback_back(void);        /* the track stock Shuffle's Previous left, once; else -1 */
int playback_peek(unsigned at); /* stock Shuffle's next drawn ahead from at, once; else -1 */
int shuffle_forced(void);       /* navigation.c: a Play next stock Shuffle goes to next, or -1 */
unsigned playback_upcoming(unsigned *out, unsigned max); /* Up Next: queue indices, in play order */
/* Play Next / Add: the tracks land at pos+1 (next) or the end; returns that index */
unsigned playback_queue_insert(void *queue, void *add, int next);
void playback_added(void); /* also when an empty queue takes its first songs */
void playback_pick_begin(void), playback_pick_end(void); /* also around a new shuffle's redraw */
int playback_has_previous(void), playback_restore_previous(void);
void queue_force(int at); /* queue_menu.c: stock Shuffle's Play Next, -1 clears it */
void playback_insert(unsigned at, unsigned n, int next); /* the advanced part alone */
int playback_queue_remove(unsigned at); /* a row out, not the playing one; 0 when none goes */
int playback_move(unsigned from); /* Up Next's hold: from plays next; its new index, else -1 */
void playback_poll(void);
void playback_speed_start(void);
void playback_track_speed(void);         /* a track's start: the folder's speed, to the decoder */
int playback_start_fits(void);           /* 0: the track at MCL_POS is too long to open */
int player_no_room(const char *path);    /* tidal.c: path too long for stock's player */
void xfade_poll(int next, int shuffled); /* crossfade.c */
void xfade_resumed(void);                /* crossfade.c */
void btmeta_poll(void);                  /* btmeta.c */
void up_next_poll(void);                 /* upnext.c: View Queue follows the playing track */
void up_next_changed(void);              /* refresh the rows after a queue or order edit */
void btmeta_seek(int target);            /* explicit track-relative seek, including while paused */
void xfade_boot(void);                   /* crossfade.c */
void xfade_save(void);                   /* crossfade.c: the slider page's change, written now */
void mono_sync(void);                    /* crossfade.c */
int playback_resumed(void *r);
void playback_save(void);
void playback_flush(void); /* a held save, now: clean ends and Standby (system.c) */
int ringnav_reboot(void);  /* a restart: the queue is saved first */
void playback_clear(void);
/* mclLoadPlayList's loads so far: a queue loaded later is another one (addon.c stream_queue) */
extern unsigned playback_loads;
#define WHEEL_PCT_MIN 10 /* the slowest: 140 units a tick, 0.7 of a turn */
int wheel_pct(void);     /* Wheel sensitivity, WHEEL_PCT_MIN-200%, 50 unless set */
void wheel_set_pct(int n);
void wheel_guard_reset(void);
void wheel_remote(int n); /* a card app's n ticks, clockwise for n > 0 */
int ringnav_post_key(void *loop, int pressed, int key); /* input_gates.c: SyncLink's keys' poster */
int ringnav_queue_event(void *loop, const unsigned *r); /* the UI loop's queue's one way in */
extern int wheel_guard; /* Volume guard: the screen-off wheel's guard, 0 off */
/* iPod: while wheel_raw is set the wheel posts no ticks and adds its raw travel to wheel_travel,
 * 200 units a turn, rising anticlockwise (a card game, Now Playing's lyrics, 2: Cover Flow's
 * thumb, whose travel still counts towards Return's stop and which reads wheel_mute); wheel_held is
 * set while a finger is on the wheel */
extern volatile int wheel_raw, wheel_travel, wheel_held, wheel_mute;
enum { WHEEL_TICKS, WHEEL_RAW, WHEEL_THUMB }; /* wheel_raw's values: off, 1, 2 */
extern volatile unsigned wheel_frame_at;      /* the wheel's last frame with pressure */
enum { THUMB_MOVED = 1, THUMB_TURNED = 2, THUMB_CLICK = 4 }; /* coverflow_wheel_poll's answer */
int playback_keeps(void *q, int at), restart_armed(int key);
void playback_np(void);
#endif
