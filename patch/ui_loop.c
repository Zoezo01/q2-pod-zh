/* The UI loop: every pass's polls, and how long it idles, lit and dark. */
#include "navigation.h"
extern int coverflow_wheel_live(void), coverflow_wheel_poll(int usable, int gated);
extern int visualizer_live(void);

/* Now Playing on top. */
static int now_playing(void) {
    widget_t *top = window_manager_get_top_window(window_manager());
    return top && !tk_strcmp(widget_get_prop_str(top, "name", ""), "playing_page");
}

/* Now Playing's visualizer repainting, its album marquee moving or its lyrics gliding: their 40 and
 * 50 ms timers and the glide's steps would run late on an idle pass. Its progress and the lyrics'
 * follow tick every 250 ms and keep up. A card game in front too: its raw wheel posts no input to
 * stamp, and its travel goes once a pass. */
static int np_animating(void) {
    if (addon_game_front()) return 1;
    int moving = st.np_marquee && st.np_off > 0 && st.np_off < st.np_over;
    return (moving || st.lyric_glide || visualizer_live()) && now_playing();
}

/* main_loop_sleep_default paces the UI loop at 8 ms (125 Hz), screen on or off. With the backlight
 * off it first idles SCREEN_OFF_SLEEP_MS (DARK_IDLE_SLEEP_MS once nothing plays and the DAC is
 * off, unless Wake's second press may be coming); stock then finds its 8 ms gone, sleeps 0 and
 * keeps its own bookkeeping. A dark wheel turn keeps stock's pace, DARK_TURN_MS on from each tick
 * (tick_gate): an idling pass dispatched every tick it had slept through at once, so a dark turn
 * clicked in bursts and stepped the volume in jumps (#303). Every idle here is loop_wait
 * (playback.c), which a key ends at once, and a touch too with the screen on, so no input waits
 * one out; a timer or an idle another thread queues still does. For IDLE_MS after a key that
 * reached ringnav_input the dark pass is not the long one either, so a timer that key started is
 * at most SCREEN_OFF_SLEEP_MS late; a touch is not counted (its stamp is st.touch_at too), so
 * something resting on a dark screen leaves the long idle alone. A Bluetooth headset's key or ear
 * report ends the idle too (headset.c's worker). ponytail: with the screen off and quiet, what is
 * none of these (a cable, a headset plugged in, a cast starting) is seen up to DARK_IDLE_SLEEP_MS
 * late, the pace stock's own pollers have then (DARK_POLL_US). Dark mid-track (far_in_track) it
 * idles DARK_PLAY_SLEEP_MS, as the player's scheduling is a second apart then
 * (ringnav_mainscheduling), unless a card app with player=1 runs: its requests are read once a
 * pass (addon_player_live). ponytail: then a Bluetooth link change, a pulled card and EQ per
 * Output's switch are seen up to DARK_PLAY_SLEEP_MS late; stock's jack, cable and battery checks
 * are a second apart anyway (on_wm_idle_status). The first pass with it back on
 * repaints every window once, so nothing drawn while dark, or only partly, stays on screen until
 * the next input; after a centre press woke it, it also restarts Wake's window for a dropped press
 * (woke_at). With the screen on, a pass idles IDLE_SLEEP_MS once input and window animations have
 * been still for IDLE_MS, except while Now Playing animates or a card game is in front
 * (np_animating), or Cover Flow flips a cover or lands a song (coverflow_turning). */
static volatile int dark_quiet; /* read by ringnav_dark_usleep on stock's threads */
int tone_dark;                  /* this pass clicked with the screen off (ringnav_buzzer) */
int ringnav_dark_usleep(unsigned us) {
    return usleep(dark_quiet && us < DARK_POLL_US ? DARK_POLL_US : us);
}
/* The cover pollers feed only what is painted, so they slow down whenever the screen is off,
 * playing or not. ponytail: art parsed while dark can show up to DARK_POLL_US late after wake. */
int ringnav_dark_cover_usleep(unsigned us) {
    return usleep(!g_backlight_status && us < DARK_POLL_US ? DARK_POLL_US : us);
}
/* on_wm_idle_status ran player_mainscheduling every UI pass, and its mclAutoChange asks hciplayer
 * for its status and waits for the answer on the UI thread: 40 to 125 round trips a second, each
 * waking both players. It runs every MAINSCHEDULING_MS instead, DARK_POLL_US while dark and quiet:
 * a lyric line and the play-state notifications follow within that, as stock's 200 ms status sync
 * does. Dark and playing, it runs every DARK_POLL_US too from a track's second 2 while more than
 * MAINSCHEDULING_NEAR_S of its known length remain: nothing is painted, and what the round trip
 * drives happens near the end, Gapless's next file (mclAutoChange sends it under 6 s from the end)
 * and the change itself. A track's first seconds keep MAINSCHEDULING_MS for what stock does after a
 * change (a headset's or car's track info, SyncLink and DLNA notices, the play record), as do its
 * last seconds, a track that short, an unknown length, paused or lit. From a second before the
 * playing track's end
 * (player_playtime_and_length's cache, a CUE track's own end) until MAINSCHEDULING_END_MS after,
 * it runs every pass, so a change without Gapless starts as soon as stock's did; paused, it stays
 * paced. ponytail: a length that overstates the audio (a VBR MP3 without a Xing header) ends
 * outside the window, up to 100 ms late (up to DARK_POLL_US dark, if it overstates by more than
 * MAINSCHEDULING_NEAR_S); follow mclAutoChange's own end flag if that shows. While dark, a file
 * that won't play mid-track, a dead hciplayer's restart (player_reconfig) and a change to a track
 * that starts past its second 2 (resumed at its place) wait up to DARK_POLL_US. */
#define MAINSCHEDULING_MS 100
#define MAINSCHEDULING_END_MS 2000
#define MAINSCHEDULING_NEAR_S 7 /* over mclAutoChange's 6 s Gapless window, and a poll */
int ringnav_mainscheduling(void) {
    static unsigned last, end;
    static int counting;
    int sec = -1, total = 0, status = mclGetPlayStatus();
    if (status == 2) player_playtime_and_length(&sec, &total);
    int dark_mid =
        !g_backlight_status && total > 0 && sec >= 2 && total - sec > MAINSCHEDULING_NEAR_S;
    unsigned now = (unsigned)time_now_ms(),
             gap = dark_quiet || dark_mid ? DARK_POLL_US / 1000 : MAINSCHEDULING_MS;
    if (total > 0 && total - sec <= 1) end = now | !now;
    if (last && now - last < gap && !(end && now - end < MAINSCHEDULING_END_MS)) return 0;
    last = now | !now; /* never 0 */
    /* A queue's last PCM can run on silence indefinitely. Once, when stock powers the
     * DAC off after 31 s stopped, ask hciplayer to drain and close it (player_off).
     * Send only the command: demo's mclOrderStop also clears the next start's seek. */
    int timer = I(g_dacoff_time, 0);
    if (counting && timer < 0 && status == 1 && !mclGetOutputWay() &&
        media_owner() == OWNER_LOCAL && I(MCL_PRELOAD, 0) != 1 && I(MCL_FD, 0) >= 0) {
        static const char close_pcm[] = "{mcl-orderstop\\null}";
        send(I(MCL_FD, 0), close_pcm, sizeof close_pcm - 1, 0x4040); /* DONTWAIT | NOSIGNAL */
    }
    counting = timer > 0 && status == 1;
    return player_mainscheduling();
}
/* A local track playing past its second 2 with over MAINSCHEDULING_NEAR_S of its known length
 * left, and one dark idle more, so the 100 ms passes are back before that window opens. */
static int far_in_track(void) {
    int sec = -1, total = 0;
    if (mclGetPlayStatus() == 2) player_playtime_and_length(&sec, &total);
    return total > 0 && sec >= 2 &&
           total - sec > MAINSCHEDULING_NEAR_S + (DARK_PLAY_SLEEP_MS + 999) / 1000;
}

/* Cover Flow's thumb, every UI loop pass before lyric_poll, so a wheel handed between them ends up
 * the lyrics' or, rewritten next pass, the covers'. The gates ticks have, for raw travel: stock's
 * lockout after Centre or Return, as ringnav keeps it; Return's stop; no frame in WHEEL_FRESH_MS.
 * No key event comes, so a turn times the loop's idle and the screen's timeout itself. The rating
 * picker over the covers (the hold menu's Rate Album) takes the wheel back as ticks (rate_key). */
static void thumb_poll(void) {
    if (!coverflow_wheel_live()) return;
    unsigned now = (unsigned)time_now_ms();
    int gated = *(volatile signed char *)KEY_LOCKOUT > 8 - LOCKOUT_KEEP || wheel_mute ||
                (int)(now - wheel_frame_at) >= WHEEL_FRESH_MS;
    int r = coverflow_wheel_poll(usable() && !st.rate_on, gated);
    if (r) st.last_input = now;
    if (r & THUMB_TURNED) reset_poweroptions_timer(1, 1, 1);
    if (r & THUMB_CLICK) buzzeer_switch(1);
}

int ringnav_sleep(void *loop) {
    stale_heal();
    quick_poll();
    library_fill_tick(); /* 中文版：补全封面与歌词，推进任务并转动行尾的进度 */
    if (library_fill_active()) library_fill_row_text();
    headset_poll();
    headset_eq_poll();
    sound_panel_poll();
    bt_device_poll();
    bt_volume_poll();
    volume_save_poll();
    station_poll();
    tidal_poll();
    tidal_refresh();
    addon_poll();
    airplay_poll();
    playback_poll();
    resume_poll();
    scrobble_auto();
    power_poll();
    thumb_poll();
    lyric_poll();
    keep_lit_poll();
    dim_poll();
    info_poll();
    np_art_poll();
    if ((st.np_slide && widget_get_prop_int(st.np_slide, "value", 0)) || /* off the art page */
        (st.rate_on && classic_pages()))                                 /* over the picker */
        *(volatile signed char *)BC_IDLE = BC_IDLE_FULL;
    else if (st.np_spin && g_backlight_status)
        theme_pictures_poll();
    if (st.bc[0] && np_track() != st.bc_track) bc_show();
    if (!g_backlight_status) {
        unsigned now = time_now_ms();
        st.dark |= 1;
        int calm = airplayGetFlag() != 2 && (signed char)bt__recv_pageflag != 2 &&
                   now - st.wake_at >= WAKE_MS;
        int quiet = calm && I(g_dacoff_time, 0) < 0 && !media_playing();
        dark_quiet = quiet;
        int still = now - st.last_input >= IDLE_MS || st.last_input == st.touch_at;
        if (now - st.tick_at >= DARK_TURN_MS)
            loop_wait(!still                                           ? SCREEN_OFF_SLEEP_MS
                      : quiet                                          ? DARK_IDLE_SLEEP_MS
                      : calm && !addon_player_live() && far_in_track() ? DARK_PLAY_SLEEP_MS
                                                                       : SCREEN_OFF_SLEEP_MS);
    } else if (st.dark) {
        dark_quiet = 0;
        wheel_guard_reset();
        if (st.dark & 2) st.woke_at = (unsigned)time_now_ms();
        st.dark = 0;
        if (st.clock_timer) clock_show(); /* a time set while dark */
        widget_invalidate_force(window_manager(), (void *)0);
    } else if (time_now_ms() - st.last_input >= IDLE_MS &&
               !window_manager_is_animating(window_manager()) && !np_animating() &&
               !coverflow_turning())
        loop_wait(IDLE_SLEEP_MS);
    tone_dark = 0; /* after the polls: a click of theirs is this pass's too */
    return stock_sleep_trampoline(loop);
}
