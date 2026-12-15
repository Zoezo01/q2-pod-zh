/* The volume each output keeps, its saves, Bluetooth's absolute volume, and the output a helper
 * outside hciplayer plays on (output_device, dac_take). */
#include "navigation.h"

/* A volume's save waits until the level has been still for VOLUME_SAVE_MS (volume_save_poll, every
 * UI pass): stock saves each step, and a save rewrites config.ini whole on the flash and runs a
 * system("sync") shell on the UI thread (docs/internals.md#settings-writer), so a turn of the
 * wheel was a save a tick, and a headset's held key one each bt_volume_poll. A save for another
 * volume key writes the held one first. A failure waits another VOLUME_SAVE_MS, still under its
 * own key even across an output change. volume_save_flush writes now: before a saved level
 * is read back (ringnav_output, airplay.c), Standby's suspend and a clean end; with no config.ini
 * (Reset Settings Only removed it before its reboot) it drops it, as stock's writer would make a
 * file of that one key (the full factory reset removes it too). ponytail: the save is written on a
 * UI pass about VOLUME_SAVE_MS after the last change, so a stall of the UI, a crash or the
 * watchdog's restart right after a change leaves it unwritten, and an unclean end starts with the
 * level from before (louder, if the volume was just turned down); writing the level without the
 * whole settings file (a small file of its own) would lift it. */
#define VOLUME_SAVE_MS 3000 /* over BT_VOLUME_SLOW_MS, so a key held dark is one save too */
/* The current gesture first, then only failed saves. Keep wired, AirPlay and two headsets
 * through a flash outage. A fifth distinct level displaces the oldest still unwritten. */
#define VOLUME_SLOTS 4
typedef struct {
    int key, value; /* key: 0 none held, 1 PLAYSET VOLUME, 2 Bluetooth's, 3 Q2POD AIRVOL */
    unsigned at;
    char bt[16]; /* key 2's device as the save came (bt_volume_key): "" PLAYSET BT_VOLUME */
} volume_save_t;
static volume_save_t vsave[VOLUME_SLOTS] __attribute__((section(".scratch")));

static const char *volume_name(const volume_save_t *v) {
    if (v->key == 1) return "VOLUME";
    if (v->key == 3) return "AIRVOL";
    return v->bt[0] ? v->bt : "BT_VOLUME";
}
static const char *volume_section(const volume_save_t *v) {
    return v->key == 1 || (v->key == 2 && !v->bt[0]) ? "PLAYSET" : "Q2POD";
}

/* A flush can fail. A switch back to that output must still use its last level. */
int volume_value(const char *section, const char *key, int def) {
    for (int i = 0; i < VOLUME_SLOTS; i++) {
        const volume_save_t *v = &vsave[i];
        if (v->key && !tk_strcmp(volume_name(v), key) && !tk_strcmp(volume_section(v), section))
            return (unsigned)v->value <= 100 ? v->value : def;
    }
    return config_value(section, key, 101, def);
}

static void volume_write(volume_save_t *v) {
    if (access("/mnt/data/config.ini", 0)
            ? *__errno_location() == 2 /* reset: ENOENT */
            : !stock_write_config_trampoline(v->value, volume_section(v), volume_name(v)))
        v->key = 0;
    else
        v->at = (unsigned)time_now_ms();
}

void volume_save_flush(void) {
    for (int i = 0; i < VOLUME_SLOTS; i++)
        if (vsave[i].key) volume_write(&vsave[i]);
}
void volume_save_poll(void) {
    for (int i = 0; i < VOLUME_SLOTS; i++)
        if (vsave[i].key && (unsigned)time_now_ms() - vsave[i].at >= VOLUME_SAVE_MS)
            volume_write(&vsave[i]);
}

/* Keep stock VOLUME for wired/USB and boot; Bluetooth saves its own level (bt_volume.c: each
 * device's), and an AirPlay speaker its own while it plays (airplay.c). Smart Wi-Fi's own toggles
 * of the Wi-Fi switch save nothing (smart_config). */
int ringnav_write_config(int value, const char *section, const char *key) {
    if (smart_config(section, key)) return 0;
    int volume = 0; /* vsave's key */
    if (!tk_strcmp(section, "PLAYSET") && !tk_strcmp(key, "VOLUME"))
        volume = airplay_on() ? 3 : mclGetOutputWay() == 1 ? 2 : 1;
    else if (!tk_strcmp(section, "Q2POD") && !tk_strcmp(key, "AIRVOL"))
        volume = 3; /* airplay.c's own, as a speaker stops */
    if (!volume) return stock_write_config_trampoline(value, section, key);
    const char *bt = bt_volume_key();
    /* Replace an earlier failure for this exact output, so it can never undo a newer level. */
    int i = 0;
    while (i < VOLUME_SLOTS &&
           (vsave[i].key != volume || (volume == 2 && tk_strcmp(vsave[i].bt, bt))))
        i++;
    if (i) {
        if (vsave[0].key) volume_write(&vsave[0]);
        if (i == VOLUME_SLOTS) {
            i = 0;
            while (i < VOLUME_SLOTS - 1 && vsave[i].key) i++;
        }
        memmove(vsave + 1, vsave, i * sizeof *vsave);
    }
    vsave[0].key = volume, vsave[0].value = value, vsave[0].at = (unsigned)time_now_ms();
    memcpy(vsave[0].bt, bt, sizeof vsave[0].bt);
    return 0;
}

int ringnav_output(int way) {
    int old = mclGetOutputWay();
    int changed = (old == 1) != (way == 1);
    if (changed && way == 1) bt_volume_device(); /* during a cast too, for airplay.c's end */
    if (changed &&
        !airplay_on()) { /* a speaker's level stays its own; airplay.c swaps back at its end */
        write_int_config(g_volume, "PLAYSET", "VOLUME");
        volume_save_flush();
        g_volume = (unsigned char)output_volume(way, g_volume);
        headset_volume_reset();
    }
    int result = stock_output_trampoline(way);
    if (changed) device_set_volume(g_volume, 1);
    return result;
}

/* AVRCP absolute volume, as in PR #3. libbtctl returns 0 on a successful write.
 * Keep stock software gain unless the headset accepted the requested level. */
static int bt_audio_ready(void) {
    return pod_value(POD_BT_LINK) && g_bluetoothflag && bt_linkstatus &&
           *(const volatile int *)bt_showcoding > 0 && !bt__recv_pageflag && mclGetOutputWay() == 1;
}

static struct {
    unsigned checked;
    int ready, last, failed; /* failed: the headset refused the last absolute volume */
} btvol __attribute__((section(".scratch")));

void headset_volume_reset(void) { btvol.ready = 0; }

static int bt_sync_volume(int left, int right) {
    unsigned cur = (unsigned)btctl_transport_get_volume();
    if (cur > 127) return btvol.failed = 1, 0; /* no absolute volume (yet): the slow pace */
    int v = left > right ? left : right;
    v = v < 0 ? 0 : v > 100 ? 100 : v;
    /* 128 headset steps onto 101: one that already reads as v stays, so the headset's own steps
     * hold */
    if ((int)(cur * 100 + 63) / 127 != v) {
        unsigned want = (v * 127 + 50) / 100;
        if (btctl_transport_set_volume(want)) return btvol.failed = 1, 0;
        cur = want;
    }
    btvol.last = cur;
    btvol.failed = 0;
    return 1;
}

int headset_gain(void) { return bt_audio_ready() && btvol.ready && g_volume ? 100 : g_volume; }

/* The output in use for a source app's sink (source.c, q2video -s) and a card game's sound
 * (addon.c): 0 for the headphone DAC, which keeps the volume set. Bluetooth's is hciplayer's soft
 * volume, so the helper gets headset_gain() in vol (5 bytes: g_volume, or 100 for a volume above 0
 * while the headset's own is synced) to apply it the same way, on hciplayer's own plug:bluealsa
 * (the device demo writes to /mnt/data/asound.conf). A USB DAC is "usb", which the helper finds in
 * /proc/asound/cards (plughw, for its rate): with g_volume when its volume is soft, else "h" and
 * the volume, which the helper leaves to the DAC. */
const char *output_device(char *vol) {
    int way = mclGetOutputWay();
    /* A USB DAC's volume is in software, hciplayer's as Bluetooth's, only when the USB volume is
     * variable (g_usbvol_mode) and the DAC has no volume control of its own: mclUsbAudioSetVol then
     * finds none (USB_MIXER -2) and tells hciplayer {mcl-softvolflag\1}. Otherwise the DAC applies
     * it. */
    tk_snprintf(vol, 5, way == 2 && !(g_usbvol_mode && I(USB_MIXER, 0) == -2) ? "h%u" : "%u",
                way == 1 ? headset_gain() : g_volume);
    return way == 1 ? "plug:bluealsa" : way == 2 ? "usb" : 0;
}

/* hciplayer off the PCM before a helper outside it opens the output (output_device). Playing or
 * paused: stock's stop, whose mclStop waits for hciplayer to close it. Stopped, that stop sends
 * hciplayer nothing (mclStop with demo not playing only notes the status), yet a queue's natural
 * end left the PCM open and RUNNING on ALSA's silence fill with nothing written, and a helper's
 * open failed busy: mcl-orderstop closes it, the jacks' drained first, while hciplayer isn't
 * playing (docs/internals.md, The old track's end). The queue keeps its position.
 * ponytail: on Bluetooth hciplayer ignores mcl-orderstop and keeps its bluealsa PCM. */
void player_off(void) {
    if (mclGetPlayStatus() != 1)
        player_stop();
    else
        mclOrderStop();
}

/* The headphone output readied as stock's player_start readies it before each track (headset mode,
 * DAC powered, PCM mode, unmuted, the volume); Bluetooth's way left alone. For a source app's
 * sink (source.c) and a card game's sound (addon.c). */
void dac_take(void) {
    if (g_headset_output < 2)
        config_outputchannel(g_headset_output, 2);
    else if (I(g_dacoff_time, 0) < 0)
        mclSetDacPwr(1);
    mclSetPcmMode();
    mclSetMute(0);
    device_set_volume(g_volume, 1);
}

/* Absolute zero still needs software mute. Unsupported/failed writes retain stock gain. */
int ringnav_btvol(int left, int right) {
    if (bt_audio_ready()) {
        btvol.ready = bt_sync_volume(left, right);
        if (btvol.ready && (left > 0 || right > 0)) {
            int volume = left > right ? left : right;
            return stock_btvol_trampoline(left <= 0 ? 0 : left * 100 / volume,
                                          right <= 0 ? 0 : right * 100 / volume);
        }
    }
    return stock_btvol_trampoline(left, right);
}

/* Every 400 ms lit; dark, every BT_VOLUME_LIMIT_MS while a volume limit has to be held on the
 * headset's own keys, else BT_VOLUME_SLOW_MS, so a long dark session doesn't wake libbtctl 2.5
 * times a second for a volume nobody sees. A headset that refuses or can't report absolute volume
 * gets the slow pace lit too. ponytail: dark, the headset's keys can pass the limit for up to
 * BT_VOLUME_LIMIT_MS before it is pulled back. */
void bt_volume_poll(void) {
    unsigned now = time_now_ms();
    unsigned gap = btvol.failed                       ? BT_VOLUME_SLOW_MS
                   : g_backlight_status               ? 400u
                   : btvol.ready && g_maxvolume < 100 ? BT_VOLUME_LIMIT_MS
                                                      : BT_VOLUME_SLOW_MS;
    if (now - btvol.checked < gap) return;
    btvol.checked = now;
    if (!bt_audio_ready()) {
        btvol.ready = btvol.failed = 0;
        return;
    }
    if (!btvol.ready) {
        device_set_volume(g_volume, 0); /* Reuse stock's Balance calculation on reconnect. */
        return;                         /* Initial connection preserves Q2 volume. */
    }
    int cur = btctl_transport_get_volume();
    if (cur < 0 || cur > 127) {
        btvol.ready = 0;
        device_set_volume(g_volume, 0);
        return;
    }
    if (cur == btvol.last) return;
    int v = (cur * 100 + 63) / 127;
    int limit = g_maxvolume < 100 ? g_maxvolume : 100;
    if (v > limit) v = limit;
    btvol.last = cur;
    g_volume = (unsigned char)v;
    *(volatile signed char *)0xa527f5u = (signed char)v; /* stock responseSetVolume's level */
    device_set_volume(v, 1);
    write_int_config(v, "PLAYSET", "VOLUME");
    vol_set(v);
}
