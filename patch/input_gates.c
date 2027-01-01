/* What every input event passes before the window manager: the wheel, chord, Centre + Return and
 * wake gates, the dimmed screen's touch, a touch whose release went missing, the keys' hold time,
 * posted keys and the key tone. */
#include "navigation.h"

/* The window manager's pointer stays "pressed" when a touch's release never reaches it: every tick
 * and Centre press on a list is then dropped (ringnav's gate) and the selection stays hidden until
 * a tap; a stuck pull-down (quick_stuck) stays
 * too. The release went missing in the input queue (playback.c ringnav_queue_event, the found
 * way, now closed); this is the backstop for any other. A press with no pointer event reaching the
 * window manager (ringnav_input) within STALE_TOUCH_MS gets an abort, so a pressed row drops its
 * press and cannot click, then the release stock never got, at the touch's last place: only that
 * path clears the flag (input_device_status_on_input_event, 0x6b74c4). A finger resting that long
 * is lifted too; its real lift then finds the flag clear and does nothing (0x6b7390). ponytail:
 * STALE_TOUCH_MS is a guess, and that the flag is what window_manager_get_pointer_pressed reads
 * (vtable +0x44) and that widgets drop a press on the abort are AWTK's source, not traced in demo;
 * the time stamped here holds a wrong guess to one try per STALE_TOUCH_MS.
 * --dev builds only (Q2POD_DEV): each heal, STALE_NOTES a boot, goes to q2-wheel.log, which the
 * next boot appends to the card's (tools/build.py WHEEL_LOG_HOOK): the page, the pull-down's state
 * and slide timer, the touch thread's own down flag (LOOP_PRESSED) and the last pointer event. */
#define STALE_NOTES 8
static void stale_note(unsigned age) {
    if (st.stale_notes >= STALE_NOTES) return;
    st.stale_notes++;
    unsigned char *loop = main_loop();
    widget_t *top = window_manager_get_top_window(window_manager());
    char s[160];
    tk_snprintf(s, sizeof s,
                "== wheel: stale press at %u s: top=%s pull-down=%d slide=%d thread=%d "
                "last=%x %u ms ago\n",
                (unsigned)time_now_ms() / 1000, top ? widget_get_prop_str(top, "name", "") : "-",
                I(g_dropdown_menu_state, 0), top ? widget_get_prop_int(top, "timer_idex", -1) : -1,
                loop ? loop[LOOP_PRESSED] : -1, st.touch_type, age);
    void *f = fopen("/mnt/data/q2-wheel.log", "ab");
    if (!f) return;
    fputs(s, f);
    fclose(f);
}
void stale_heal(void) {
    widget_t *wm = window_manager(), *top = window_manager_get_top_window(wm);
    unsigned now = (unsigned)time_now_ms(), age = now - st.touch_at, abort_event[12], up[12];
    if (age < STALE_TOUCH_MS || !window_manager_get_pointer_pressed(wm)) return;
    if (Q2POD_DEV) stale_note(age);
    st.touch_at = now;
    if (top)
        widget_dispatch_event_to_target_recursive(
            top, pointer_event_init(abort_event, EVT_POINTER_ABORT, top, 0, 0));
    stock_input_trampoline(
        wm, pointer_event_init(up, EVT_POINTER_UP_BEFORE - 1, wm, st.touch_x, st.touch_y));
}

/* The first press has already reached AWTK. Keep its timer and send it its release, without
 * the click. The second stays here, as do both buttons' repeats. */
static struct {
    unsigned first, down, seen, return_hold;
    int target;
    widget_t *top;
} pair __attribute__((section(".scratch")));

/* Hold time (HOLD_KEYS in tools/build.py; docs/internals.md#queue-menu): Play/Pause and Return fire
 * their long press after KEY_HOLD_MS, every other key stock's 1000 ms (500 for key 232, unused on
 * the Q2). ringnav_hold_timer replaces the key-down's timer_add, ringnav_hold_info the timer's
 * threshold lookup. */
#define KEY_HOLD_MS 700
static const int hold_info[][2] = { { KEY_PLAY, KEY_HOLD_MS }, { KEY_RETURN, KEY_HOLD_MS } };
const int *ringnav_hold_info(void *ids, int key) {
    for (unsigned i = 0; i < sizeof hold_info / sizeof *hold_info; i++)
        if (hold_info[i][0] == key) return hold_info[i];
    return ((const int *(*)(void *, int))0x6b77fc)(
        ids, key); /* input_device_status_find_key_long_press_info */
}
unsigned ringnav_hold_timer(int (*fn)(const void *), void *ids, unsigned ms, int key) {
    unsigned id = timer_add(fn, ids, key == KEY_PLAY || key == KEY_RETURN ? KEY_HOLD_MS : ms);
    if (key == KEY_CENTER) st.centre_hold = id; /* chord_gate may end it */
    if (key == KEY_RETURN) pair.return_hold = id;
    return id;
}

/* With the screen off Return never reaches the UI, so a bump of Back leaves the page alone.
 * Wake: Double press. With the screen off, a lone centre press (the power key, which wakes it)
 * never reaches the UI, so a pocket bump stays dark; one within WAKE_MS after it passes, press and
 * release, so holding that second press still powers off. With Single press it passes at once.
 * Either way a passing press clears Standby's resume guard, so its release is not dropped, and
 * another centre press within WAKE_MS of it, or of the first UI loop pass with the screen lit, is
 * dropped with its release (wake_eat): turning the screen on (on_wm_keyup_fun) and that pass's
 * paint stall the loop about that long, so a blind second press is dispatched only after. A blind
 * double press only wakes, without clicking the selected row or turning the screen off again.
 * Repeated downs share their press's fate, including a dropped press's release. A passing hold
 * keeps stock's downstream long-press power-off. Other keys pass: the wheel and media work
 * dark. Returns 1 to drop the event. */
static void woke(unsigned now) { /* a passing dark press: not Standby's resume key */
    *(volatile unsigned char *)BOOT_KEY_GUARD = 0;
    st.woke_at = now;
    st.dark |= 2; /* ringnav_sleep restarts woke_at once the screen is lit */
}
static int wake_gate(event_t *e) {
    unsigned type = (unsigned)I(e, EVENT_TYPE), now = (unsigned)time_now_ms();
    if (type != EVT_KEY_DOWN && type != EVT_KEY_LONG && type != EVT_KEY_UP) return 0;
    unsigned key = (unsigned)I(e, EVENT_KEY);
    if (!g_backlight_status && key == KEY_RETURN) return 1;
    if (type == EVT_KEY_LONG) return 0; /* stock generates this downstream of the input hook */
    if (key != KEY_CENTER) return 0;
    /* Consume Standby's release guard once; our dropped press already drops its release. */
    if (type == EVT_KEY_DOWN && !g_backlight_status && *(volatile unsigned char *)BOOT_KEY_GUARD) {
        st.wake_down = 0;
        *(volatile unsigned char *)BOOT_KEY_GUARD = 0;
    }
    if (type == EVT_KEY_UP)
        st.wake_down = 0;
    else {
        if (st.wake_down) return st.wake_down == 2;
        st.wake_down = 1;
    }
    if (type == EVT_KEY_UP && st.wake_eat) {
        st.wake_eat = 0;
        return 1;
    }
    /* every press sets it, so one whose release never came (Standby while held) leaves none */
    if (type == EVT_KEY_DOWN && (st.wake_eat = now - st.woke_at < WAKE_MS)) {
        st.wake_down = 2;
        return 1;
    }
    if (!st.wake_double || g_backlight_status) { /* wake_pass is read by power_poll */
        if (!g_backlight_status && type == EVT_KEY_DOWN) woke(now);
        return st.wake_pass = 0;
    }
    if (type == EVT_KEY_UP) {
        int pass = st.wake_pass;
        st.wake_pass = 0;
        return !pass;
    }
    st.wake_pass = now - st.wake_at < WAKE_MS;
    st.wake_at = st.wake_pass ? 0 : now;
    if (st.wake_pass)
        woke(now);
    else
        st.wake_down = 2;
    return !st.wake_pass;
}

/* A loose wheel, or a thumb on its rim between two buttons, can close Centre with an edge button
 * (Return, Play/Pause, Previous, Next). A Centre press that starts while one is held, within
 * CHORD_MS of its press, is dropped whole (its repeats and release too), before the wake gate sees
 * it; the edge button keeps its own. Centre pressed first passes, but an edge press within
 * CHORD_MS of it ends Centre's hold timer (ringnav_hold_timer), so a rim press held near a corner
 * never reaches stock's Centre hold, the Shut Down dialog, nor clicks (centre_rim: ringnav stops
 * its release). Return's hold (Now Playing, Home) can
 * ghost a second press as it lets go: a Return press starting within RETURN_GHOST_MS of a hold's
 * release is dropped whole too. A Centre press that starts while a card game has the keys
 * (addon_game_keys) passes, its repeats and release too: its D-pad and A pressed together.
 * ponytail: CHORD_MS bounds a Return release that never came (Standby while held);
 * RETURN_GHOST_MS is the tuning knob, and only a ghost after the release is caught. Returns 1 to
 * drop the event. */
#define CHORD_MS 500
#define RETURN_GHOST_MS 135
/* a held key's repeat follows within 258 ms: a down later than this is a new press, its last
 * release lost */
#define REPEAT_MS 300
static int chord_gate(event_t *e) {
    unsigned type = (unsigned)I(e, EVENT_TYPE), key = (unsigned)I(e, EVENT_KEY);
    unsigned now = (unsigned)time_now_ms();
    if (type != EVT_KEY_DOWN && type != EVT_KEY_LONG && type != EVT_KEY_UP) return 0;
    unsigned edge = key == KEY_RETURN     ? 1
                    : key == KEY_PLAY     ? 2
                    : key == KEY_BACK_BTN ? 4
                    : key == KEY_FWD_BTN  ? 8
                                          : 0;
    if (edge && type == EVT_KEY_UP)
        st.edge_held &= ~edge;
    else if (edge &&
             (!(st.edge_held & edge) || (type == EVT_KEY_DOWN && now - st.edge_seen > REPEAT_MS))) {
        st.edge_held |= edge;
        st.edge_at = now;
        if (st.centre_at && (int)(now - st.centre_at) < CHORD_MS) {
            st.centre_rim = 1;                                /* the rim's Centre: no click */
            if (st.centre_hold) timer_remove(st.centre_hold); /* nor hold */
            st.centre_hold = 0;
        }
    }
    if (edge && type != EVT_KEY_UP) st.edge_seen = now;
    if (key == KEY_RETURN) {
        if (type == EVT_KEY_UP) pair.return_hold = 0;
        if (type == EVT_KEY_DOWN && !st.return_at &&
            (!st.return_eat || now - st.return_eat_at > REPEAT_MS))
            st.return_eat = st.return_up && (int)(now - st.return_up) < RETURN_GHOST_MS;
        if (st.return_eat) {
            st.return_eat_at = now;
            if (type == EVT_KEY_UP) st.return_eat = st.return_up = 0;
            return 1;
        }
        if (type == EVT_KEY_UP) {
            /* A shortcut cancelled the hold. Allow 1 ms for return_at's | 1. */
            st.return_up =
                !pair.down && st.return_at && now - st.return_at + 1 >= KEY_HOLD_MS ? now | 1 : 0;
            st.return_at = 0;
        } else if (!st.return_at) {
            st.return_at = now | 1; /* never 0 while held */
            /* a hold's release can miss stock's filter as the windows close: its latch is stale */
            if (type == EVT_KEY_DOWN) *(volatile unsigned char *)RETURN_RELEASE_LATCH = 0;
        }
        return 0;
    }
    if (key != KEY_CENTER) return 0;
    int fresh = type == EVT_KEY_DOWN && (!st.chord_eat || now - st.chord_at > REPEAT_MS);
    if (fresh) /* at the press: a hand-off to or from a card game mid-press keeps its fate */
        st.chord_eat = !addon_game_keys() && st.edge_held && now - st.edge_at < CHORD_MS ? 1 : -1;
    if (fresh) st.centre_rim = 0;
    st.chord_at = now;
    int eat = st.chord_eat > 0;
    if (type == EVT_KEY_UP) st.chord_eat = st.centre_hold = 0;
    /* a passing press: its time, for an edge press after it; its release ends that */
    if (!eat)
        st.centre_at = type == EVT_KEY_UP ? 0 : st.centre_at && !fresh ? st.centre_at : now | 1;
    return eat;
}

/* A lit page, Quick Settings or the DSP Panel itself. Prompts, keyboards, wake gestures and games
 * keep their own keys. Check again at release in case the page went away during the chord. */
static widget_t *pair_page(widget_t *wm) {
    if (!usable() || st.dark || g_power_longkey || g_ingore_bootkey_flag ||
        *(volatile unsigned char *)BOOT_KEY_GUARD || addon_game_front() || addon_game_keys() ||
        pointer_down() || window_manager_is_animating(wm))
        return 0;
    widget_t *top = window_manager_get_top_window(wm);
    if (!top) return 0;
    const char *page = widget_get_prop_str(top, "name", "");
    if (!tk_strcmp(page, "statusbar_dialog") || sound_panel_page(top)) return top;
    if (!tk_strcmp(page, "confirminfo_dialog") || tk_strcmp(widget_get_type(top), "window"))
        return 0;
    return top;
}

/* Either order, with both down inside the rim guard's window. The first key's real up
 * clears AWTK's key state. Wait for both ups before giving the keys to a new app or dialog. */
static int pair_input(widget_t *wm, event_t *e) {
    unsigned type = (unsigned)I(e, EVENT_TYPE);
    if (type != EVT_KEY_DOWN && type != EVT_KEY_LONG && type != EVT_KEY_UP) return 0;
    unsigned key = (unsigned)I(e, EVENT_KEY);
    if (key != KEY_CENTER && key != KEY_RETURN) return 0;
    unsigned now = (unsigned)time_now_ms(), bit = key == KEY_CENTER ? 1 : 2;
    if (pair.down && type == EVT_KEY_DOWN && now - pair.seen > REPEAT_MS)
        pair.down = 0; /* a lost release, as in chord_gate */
    if (pair.down) {
        pair.seen = now;
        if (type != EVT_KEY_UP) {
            pair.down |= bit;
            return 1;
        }
        if (key == pair.first) {
            chord_gate(e);
            wake_gate(e);
            /* A game behind Now Playing also tracks which keys belong to the player. */
            if (!addon_game_input(e)) stock_input_trampoline(wm, e);
            pair.first = 0;
        }
        pair.down &= ~bit;
        if (!pair.down && pair.top == pair_page(wm)) centre_return_open(pair.top, pair.target);
        return 1;
    }
    if (type != EVT_KEY_DOWN || now - st.woke_at < WAKE_MS || st.return_eat) return 0;
    if (key == KEY_CENTER) {
        if (st.chord_eat || st.edge_held != 1 || !st.return_at ||
            (int)(now - st.return_at) >= CHORD_MS)
            return 0;
    } else if (st.edge_held || !st.centre_at || st.wake_down != 1 || st.centre_rim ||
               (int)(now - st.centre_at) >= CHORD_MS ||
               (st.return_up && (int)(now - st.return_up) < RETURN_GHOST_MS))
        return 0;
    pair.top = pair_page(wm);
    if (!pair.top || (pair.target = centre_return_target()) == SHORTCUT_NONE) return 0;
    pair.down = 3;
    pair.seen = now;
    pair.first = key == KEY_CENTER ? KEY_RETURN : KEY_CENTER;
    stop_timer(key == KEY_CENTER ? &pair.return_hold : &st.centre_hold);
    drop_input();
    st.held = 0;
    reset_poweroptions_timer(1, 1, 1);
    return 1;
}

/* ringnav: 1 stops a rim press's Centre release (centre_rim), which clicks nothing. Under stock's
 * power-key rules it goes on to stock, which drops it too and clears them. */
int rim_centre(unsigned key) {
    if (pair.down && key == pair.first) return 1;
    if (key != KEY_CENTER || !st.centre_rim) return 0;
    st.centre_rim = 0;
    return !g_power_longkey && !g_ingore_bootkey_flag && !*(volatile unsigned char *)BOOT_KEY_GUARD;
}

/* main_loop_post_key_event: its one caller, on_wm_idle_status, posts SyncLink's (Eddict Player's)
 * play/pause, previous and next as a press and a release for the loop to dispatch later, stamped
 * with time_now_ms; a card app's keys and wheel come here too (addon_player.c, wheel_remote). Each
 * post keeps its key and the time around it, so ringnav_input knows it: POSTED of them, a request's
 * 50 wheel ticks and its keys. */
#define POSTED 128
static struct {
    unsigned key, from, to;
} posted[POSTED] __attribute__((section(".scratch")));
extern int stock_post_key_trampoline(void *, int, int);
int ringnav_post_key(void *loop, int pressed, int key) {
    static unsigned next __attribute__((section(".scratch")));
    unsigned from = time_now_ms();
    int ret = stock_post_key_trampoline(loop, pressed, key);
    next = (next + 1) % POSTED;
    posted[next].key = key & 255;
    posted[next].from = from;
    posted[next].to = time_now_ms();
    return ret;
}
static int remote_key(event_t *e) {
    unsigned key = (unsigned)I(e, EVENT_KEY), t = (unsigned)I(e, EVENT_TIME);
    for (int i = 0; i < POSTED; i++)
        if (posted[i].key == key && t - posted[i].from <= posted[i].to - posted[i].from)
            return posted[i].key = 0, 1;
    return 0;
}

/* A wheel tick needs a ring frame with pressure within WHEEL_FRESH_MS (wheel_sample stamps it
 * before it posts), and no stop from Return, so a tick with no finger behind it goes no further,
 * whatever posted it. Its release follows its press, so AWTK never keeps a press with no release.
 * replay_wheel calls ringnav itself and never passes here. Signed: a frame can stamp after the
 * clock is read. ponytail: ticks queued behind a UI stalled past WHEEL_FRESH_MS after the last
 * frame go too; a flick's tail, raise the knob if it is ever missed. */
static int tick_gate(event_t *e) {
    unsigned type = (unsigned)I(e, EVENT_TYPE), key = (unsigned)I(e, EVENT_KEY);
    if ((type != EVT_KEY_DOWN && type != EVT_KEY_UP) || (key != KEY_PREV && key != KEY_NEXT))
        return 0;
    unsigned bit = key == KEY_NEXT ? 2 : 1;
    if (type == EVT_KEY_UP) {
        int drop = (st.tick_drop & bit) != 0;
        st.tick_drop &= ~bit;
        return drop;
    }
    int muted = wheel_mute;
    unsigned now = (unsigned)time_now_ms();
    if (!muted && (int)(now - wheel_frame_at) < WHEEL_FRESH_MS) {
        st.tick_drop &= ~bit;
        st.tick_at = now;
        return 0;
    }
    st.tick_drop |= bit;
    return 1;
}
/* A wheel tick's step of the volume, as stock's dialog makes it (volume_dialog_on_keyup): within 0
 * and the volume limit, set and saved. */
void vol_step(unsigned key) {
    int value = g_volume + (key == KEY_NEXT ? 1 : -1);
    if (value < 0) value = 0;
    if (value > g_maxvolume) value = g_maxvolume;
    if (value > 100) value = 100;
    if (value == g_volume) return;
    g_volume = (unsigned char)value;
    device_set_volume(value, 1);
    write_int_config(value, "PLAYSET", "VOLUME");
}
/* check_to_poweroption counts the screen's seconds down to zero. Follow that timer so a
 * page keeping the display awake (or a wheel turn) also cancels the warning. Only the
 * panel changes, never the saved brightness. Stock restores it on waking from dark. */
static int dimmed, dim_touch;

static void undim(void) {
    if (dimmed && g_backlight_status) toolSetBackLight(g_lightness + 1);
    dimmed = 0;
}

void dim_poll(void) {
    int left = I(g_backlight_time, 0);
    if (addon_game_dimmed()) {
        dimmed = 0; /* the game owns the panel, even behind Now Playing */
        return;
    }
    if (!g_backlight_status || left <= 0 || left > 3 || !g_lightness || addon_game_front()) {
        undim();
    } else if (!dimmed) {
        toolSetBackLight(1);
        dimmed = 1;
    }
}

/* Consume the whole waking gesture, including a drag off the row. A new down starts
 * afresh even if the preceding up was lost. Physical controls still perform their action. */
static int dim_input(unsigned type) {
    if (type == EVT_POINTER_FIRST) dim_touch = dimmed && g_backlight_status;
    if (dimmed && (type == EVT_POINTER_FIRST || type == EVT_KEY_DOWN)) {
        undim();
        if (g_backlight_status) reset_poweroptions_timer(1, 1, 1);
    }
    if (!dim_touch || type < EVT_POINTER_FIRST || type > EVT_POINTER_ABORT) return 0;
    if (type == EVT_POINTER_UP_BEFORE - 1 || type == EVT_POINTER_ABORT) dim_touch = 0;
    return 1;
}

/* window_manager_dispatch_input_event. Only an event the gates above pass times ringnav_sleep's
 * idle. A card game (addon.c) takes every event but the music's keys of one without the sound or
 * gameview=1, and none while Now Playing is over it, nor a key pressed there, to its release. */
int ringnav_input(widget_t *wm, event_t *e) {
    if (e && dim_input((unsigned)I(e, EVENT_TYPE))) return 0;
    if (e && tick_gate(e)) return 0;
    if (e && (pair_input(wm, e) || chord_gate(e) || wake_gate(e))) return 0;
    st.last_input = time_now_ms();
    unsigned type = e ? (unsigned)I(e, EVENT_TYPE) : 0;
    unsigned key = e ? (unsigned)I(e, EVENT_KEY) : 0;
    if (addon_game_input(e)) return 0;
    if (type >= EVT_POINTER_FIRST && type <= EVT_POINTER_ABORT) { /* a finger (stale_heal) */
        st.touch_at = st.last_input;
        st.touch_type = (int)type;
        st.touch_x = I(e, EVENT_X);
        st.touch_y = I(e, EVENT_Y);
        /* A touch that found the selection shown shows it again as it lifts, as Return by button
         * does. Armed before stock takes the lift: a tap's click (hide_outline) stops the timer,
         * so a tap still hides it until the wheel. */
        if (type == EVT_POINTER_FIRST) st.relight = !st.touch_mode || st.untouch_timer;
        if (type == EVT_POINTER_UP_BEFORE - 1 && st.relight) {
            st.relight = 0;
            rearm(&st.untouch_timer, untouch, 0);
            if (!st.untouch_timer) st.touch_mode = 0;
        }
    }
    /* the lock screen's touches and Return (lockscreen.c): here, as the other input gates are */
    if (lockscreen_input(wm, e)) return 0;
    if ((type == EVT_KEY_DOWN || type == EVT_KEY_UP || type == EVT_KEY_LONG) &&
        (key == KEY_PREV || key == KEY_NEXT || key == KEY_CENTER) && usb_prompt()) {
        reset_poweroptions_timer(1, 1, 1);
        if (type == EVT_KEY_UP) ringnav(0, e);
        return 0;
    }
    widget_t *top = window_manager_get_top_window(wm);
    if (type == EVT_KEY_UP && (key == KEY_PREV || key == KEY_NEXT) && usable() &&
        window_manager_is_animating(wm) && top &&
        !tk_strcmp(widget_get_prop_str(top, "name", ""), "playing_page")) {
        drop_input();
        st.held = 0; /* Queued list ticks never become volume ticks. */
        reset_poweroptions_timer(1, 1, 1);
        vol_step(key);
        return 0;
    }
    /* No Quick Settings over a prompt. Stock's pull-down (on_wm_tsmove_fun) stays out of its own
     * Add and Delete prompts by their flags, but not out of Shut Down? (g_poweroff_state 1, it
     * tests for 2) or a prompt of ours. Return there was stock's, and took the windows away under
     * the prompt's modal loop: Shut Down? came back with dead buttons, g_poweroff_state still 1,
     * until a restart (#303). A touch that lands with a prompt in front starts below the pull's
     * band, whatever stock recorded for it. */
    if (type == EVT_POINTER_FIRST) {
        int ret = stock_input_trampoline(wm, e);
        widget_t *front = window_manager_get_top_window(wm);
        if (front && !tk_strcmp(widget_get_prop_str(front, "name", ""), "confirminfo_dialog") &&
            I(g_pressdown_y, 0) < QS_PULL_Y)
            I(g_pressdown_y, 0) = QS_PULL_Y;
        return ret;
    }
    if ((type != EVT_KEY_DOWN && type != EVT_KEY_UP) || !remote_key(e))
        return stock_input_trampoline(wm, e);
    /* Buttons lock is the buttons': stock's dark lock filters would drop SyncLink's keys (#113) */
    unsigned char lock = g_keylock_flag;
    g_keylock_flag = 0;
    int ret = stock_input_trampoline(wm, e);
    g_keylock_flag = lock;
    return ret;
}

/* buzzeer_switch (0x501df8), every Key Tone click, stock's and ringnav()'s: the MCU's buzzer
 * (system("cmd_mcu write_str buzzer") when g_keytone_flag is set). Silent while headphones (either
 * jack) or a Bluetooth or USB output listen, since the buzzer is the device's own speaker;
 * hciplayer holds their PCM, so the click has no other way out. Playback alone leaves it clicking.
 * Click With Headphones (IPOD KEYTONEHP, off) keeps the buzzer clicking there too, as stock does;
 * Key Tone off is still silent.
 * Stock's system() forks a shell and cmd_mcu for every click. cmd_mcu's write_str is libhardware2's
 * mcu_open, mcu_write_data_timeout and mcu_close: an open of /dev/mcu and one ioctl (MCU_WRITE)
 * with the string, its length with the NUL and cmd_mcu's timeout, so the worker does those itself
 * and the click follows its row without the two forks. Stock's command still runs when no byte
 * went out. A worker, not the UI thread, since the ioctl waits on the MCU; a click is
 * dropped while the last one's worker runs. With the screen off a pass clicks once (tone_dark;
 * ringnav_sleep).
 */
#define MCU_WRITE 0x80044d76u /* mcu_write_data_timeout's request: {data, length, timeout} */
#define MCU_TIMEOUT 300000    /* cmd_mcu write_str's */
static volatile int tone_busy;
static void *tone_worker(void *on) {
    struct {
        const char *data;
        int len, timeout;
    } buzz = { "buzzer", 7, MCU_TIMEOUT };
    int fd = open("/dev/mcu", 2 /* O_RDWR */), sent = fd < 0 ? -1 : ioctl(fd, MCU_WRITE, &buzz);
    /* mcu_write_data returns the byte count even on timeout. After a partial write try
     * just the rest once, without waiting or sending the prefix twice. */
    if (sent > 0 && sent < buzz.len) {
        buzz.data += sent;
        buzz.len -= sent;
        buzz.timeout = 0;
        ioctl(fd, MCU_WRITE, &buzz);
    }
    if (fd >= 0) close(fd);
    if (sent <= 0) stock_buzzer_trampoline((int)(long)on);
    tone_busy = 0;
    return 0;
}
int ringnav_buzzer(int on) {
    int listening = g_po_status || g_bal_status || mclGetOutputWay();
    if ((listening && (accent(), !st.keytone_hp)) || !g_keytone_flag || tone_busy || tone_dark)
        return 0;
    unsigned long tid;
    tone_busy = 1;
    if (pthread_create(&tid, 0, tone_worker, (void *)(long)on)) {
        tone_busy = 0;
    } else {
        pthread_detach(tid);
        tone_dark = !g_backlight_status;
    }
    return 0;
}
