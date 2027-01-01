# Boot

Use [Startup Screen](#startup-screen) to pick a picture or a short video for power-on. With **Default** selected, the Q2 shows its usual splash. You can also [replace that logo](#custom-boot-logo) on the card or in a build.

| What       | Where                                                                                                                                                 |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Default    | `/mnt/data/boot-logo.jpg` if present, else `/release/assets/default/raw/images/xx/logo.jpg` or its [light version](#light-mode) (320x375 JPEGs)       |
| Drawn by   | `/usr/bin/display_logo` (libjpeg, writes `/dev/fb0`)                                                                                                  |
| Started by | `/etc/init.d/S11logo_display_shell`, as soon as `/dev/fb0` exists                                                                                     |

## Boot sequence

BusyBox `init` runs `/etc/init.d/rcS`, which starts the `S??*` scripts in order:

1. `S10mdev`, `S10mount_ubifs`: devices and the data partition.
2. `S11logo_display_shell`: in the background, polls every 20 ms for `/dev/fb0`, then runs `display_logo` on the selected picture, the first frame of a clip or the [default splash](#light-mode).
3. `S11module_driver_default`: `/module_driver/driver_default_init_script.sh` loads the drivers, among them `soc_fb.sh` (the framebuffer, so `/dev/fb0` appears and the splash is drawn) and the LCD panel.
4. `S20urandom`, `S40network`.
5. `S90play`: starts `dbus-daemon`, then the player: `/release/bin/demo`, or Boot to's app first when the card has it ([Rockbox](#rockbox)). When you choose a [startup clip](#startup-screen), `q2startup` plays it before either app starts.

demo's `platform_init` starts `checkappprocess.sh &`, the watchdog: it checks with `pgrep` that `/release/bin/demo` runs and reboots if not. Stock checks every 2 s; Q2 Pod every 10 s ([internals.md](internals.md#battery)).

## Framebuffer

`/dev/fb0` is 320x375 (portrait), 32 bpp, red at bit 16 (BGRA in memory), though the panel itself takes 16 bits a pixel (5-6-5: `lcd_h0209s.ko` sets it up with `3A 55`), with two pages: `module_driver/soc_fb.sh` loads `soc_fb.ko` with `layer0_frames=2` and `is_rotated=0`, and the driver makes `yres_virtual` = `yres` x frames. Landscape content is stored turned 90° clockwise, as the stock splash is.

- `display_logo` opens the framebuffer through `libhardware2` (`fb_open`, `fb_enable`), refuses a depth under 18 bpp, writes each pixel as `0xff000000 | R << 16 | G << 8 | B` and pans to page 0 (`fb_pan_display(fd, info, 0)`). It does not scale.
- demo's AWTK flush thread draws one page while the other is shown and swaps them with `FBIOPAN_DISPLAY`, then `FBIO_WAITFORVSYNC`. The pan is the wait: `soc_fb.sh` loads the driver with `pan_display_sync=1`, so `lcdc_pan_display` sleeps until the display controller's interrupt (`jzfb_irq_handler` wakes it) before it returns (that the controller takes the new page between two frames, so nothing tears, is inferred from that wait). `jzfb_ioctl` answers `FBIO_WAITFORVSYNC` with 0 at once. The panel's table in `lcd_h0209s.ko` (`lcdc_data`) gives 60 Hz.

## Rockbox

Q2 Pod can share the device with [Rockbox](https://github.com/DiamondBond/q2-rockbox/tree/shanlingq2), which runs from the microSD card. The Q2 starts Q2 Pod; Rockbox runs from its row in Library → Apps ([Apps that take over the device](#apps-that-take-over-the-device)), and an install doesn't change what powers on. A final **System settings → Power → Boot to** row appears while the card has a takeover app: one whose `q2app` says `takeover=1`, with its `q2-<id>`, as Rockbox 3.24 and later has. It reads **Boot to: Q2 Pod** or **Boot to:** and the app's name. Tap or Centre picks the next power-on choice: Q2 Pod, then each takeover app by name, then Q2 Pod again. The choice is saved in `/mnt/data/boot-target` as the app's id or `q2pod`, through a synced temporary file and rename. A failed save reports an error and keeps the displayed choice; with no takeover app left on the card, a tap saves nothing. Only a takeover app's id (trailing newlines aside) starts an app: a missing or invalid file is Q2 Pod, and an app gone from the card, or whose `q2app` no longer says `takeover=1`, falls back to Q2 Pod. With Boot to on an app, **holding Play/Pause while powering on** starts Q2 Pod for that session instead, and the app's exit, such as Rockbox's **Boot stock OS**, returns to Q2 Pod the same way.

Falling back to Q2 Pod leaves the saved choice in place. Even an app whose ID is now reserved can start again on older firmware. To clear the choice before a downgrade, select **Boot to: Q2 Pod**. If the row is hidden, use a shell on the player to write `q2pod` to `/mnt/data/boot-target`.

| What       | Where                                                                                      |
| ---------- | ------------------------------------------------------------------------------------------ |
| Key check  | `/usr/bin/q2boot` (`patch/boot.c`): exits 0 while Play/Pause (`md-gpio-keys`, 108) is held |
| App        | `q2-<id>` in `.q2/apps/<id>/` or `.<id>/`, with `Q2_APP_DIR` set and `q2-<id>.log` alongside |
| Started by | `S90play`, in place of `/release/bin/demo &`                                               |

When the saved choice is an app and Play/Pause is not held, `S90play` waits up to 3 s for the card's mount (`/proc/mounts`; stock's `/tmp/mmc_add` can come before it, with the whole disk's event); the card's driver polls for it, so it can't tell an empty slot from a card still being read. If the card has the app and its `q2app` says `takeover=1`, it runs the app as a takeover does and appends `exit N` to `q2-<id>.log` (a card that went read-only: it runs with no log); any exit, including 0x51 (81) from Rockbox's **Boot stock OS**, falls through to demo, which starts with its usual name so the watchdog finds it. Install Rockbox from the App Store or by unzipping its `rockbox.zip` to the card's root. An app that hangs keeps Q2 Pod away: hold Play/Pause at the next power-on, or remove `q2-<id>` from its folder with a card reader.

Wi-Fi is off while Rockbox runs: Rockbox can't use it, and the radio costs battery. An app only starts through `app()` in the hook (power-on runs `app <id> q2-<id>`, as a takeover does), so at power-on and at a takeover alike it first runs `WIFI_OFF`, `killall -9 wifi_connect.sh udhcpc wpa_supplicant; ifconfig wlan0 down`, which ends where stock's Wi-Fi off does (`networkStop`, `0x5c5b98`). `wifi_connect.sh` is there because demo may have just started it. At a takeover, `S90play` first waits 300 ms: demo is gone, so nothing new can start, and a shell it forked just before dying has time to become a process `WIFI_OFF` kills. A second pass 2 s later catches a slower one, called off if the app has already left, since demo is then starting Wi-Fi again. At a power-on nothing waits, as Wi-Fi has not started and wlan0 is down, so it changes nothing. Stock's `ifconfig wlan0 0.0.0.0` is left out, as BusyBox brings a down interface up to set an address; demo clears the address when it starts.

Nothing is saved for the way back. `wifi_switch` writes `WIFI` to `/mnt/data/config.ini` on every toggle, and demo, which follows every exit of Rockbox, runs `wifi_connect.sh` at every start whatever `WIFI` says (`initNetworkModule`, `0x5c5520`). With `WIFI=0`, `network_checkstatus` stops it again from Home's next timer (`networkStop`, `0x51cae0`), as at any power-on. So Wi-Fi comes back if it was on and stays off if it wasn't, and a forced restart during Rockbox can't lose the choice.

### Apps that take over the device

A card app whose `q2app` says `takeover=1` (caps word `takeover`, [internals.md](internals.md#card-apps)) runs in demo's place: its row, wherever it is, or Home's Shortcut set to it, ends Q2 Pod, `S90play` runs the app, and Q2 Pod starts again when it exits. Rockbox is one: its zip's `.rockbox/q2app` puts its row in Library → Apps, and `.rockbox/q2-rockbox` starts `./rockbox`. It is the way to Rockbox with Bluetooth: shut Rockbox down (Q2 Pod starts), connect the headphones in Q2 Pod, then pick **Rockbox** in Library → Apps, and Rockbox plays through them.

demo cannot start such an app itself, as it takes the screen, the keys and ALSA, so it hands over to `S90play` (addon.c `takeover`, then resume.c `ringnav_hand_over`):

1. With no `q2-<id>` in the app directory it shows "It isn't on the card" and stays.
2. It writes the app's id to `/tmp/q2pod-takeover` (`TAKEOVER_FLAG`), saves Memory Playback's queue and position with stock `save_memoryplay_info` (what power-off does), stops the player and the card apps, and hands back charging (Charge Limit) as at power-on.
3. `system("killall checkappprocess.sh; killall -9 hciplayer; sync; kill -9 $PPID")`: the watchdog would reboot once demo is gone, and hciplayer holds the DAC's PCM. demo is killed outright, so none of its exit handlers can hang.

The app runs as root, at power-on too: whatever can write the card can already rewrite what root runs there ([internals.md](internals.md#card-apps)).

`S90play` runs demo in a loop rather than `exec`ing it: when demo ends and the flag is there, it reads the id and removes the flag, stops the watchdog again (in case demo's kill came first), runs `app <id> q2-<id>` (`q2-<id>` from the app's folder, its output in `q2-<id>.log` there, as at power-on) unless the id holds anything but `a-z0-9-`, and starts demo when the app exits. Any other end of demo ends the loop, and the watchdog reboots as stock's does. If demo's status was neither 0 nor 143 (power-off), or was one of them with `/mnt/data/q2-state` still there (a clean end, `ringnav_clean_end`, removes it before demo ends, so this was not one), `S90play` first writes `/mnt/data/q2-crash.log` with the date, the status, `/proc/meminfo`, `ps`, the tail of `dmesg`, and ahead of it the OOM killer's lines from all of `dmesg` (the killer's task dump can push its first lines out of the tail), the file a library scan or Coverflow's art build was last reading and the tail of its memory record (`/tmp/q2-scan-file` and `/tmp/q2-scan.log`, `/tmp/q2-art-file` and `/tmp/q2-art.log`, from tags.c `crash_note`), when there is one, the last 60 lines of demo's stderr (`== stderr`, below) and, on a `--dev` build, the tail of its log, and syncs; the card is not written while the Q2 is going down. It is written whole (`.tmp`, then renamed) with `dmesg` first, so a reboot that cuts it short leaves the last one. At the next boot with a card mounted (it waits up to 30 s, in the background) the hook moves that file to the card as `q2-crash.log`, first renaming one there to `q2-crash.log.1` and that one to `q2-crash.log.2`, so a second crash before anyone reads the card keeps the first; without a card it waits for a later boot, as it does when the card has no room for the whole file, whose part is then removed, and once moved it never comes back. Before any of that, a `/mnt/data/q2-state` left by the last session (system.c `state_poll`, [internals](internals.md#watchdog)) means it did not end cleanly: `S90play` appends it to `q2-crash.log`, creating one that says so when there was no crash, with the phase a Coverflow open had reached when it never finished (`/mnt/data/q2-cf-trace`) and what the UI thread was doing in a stall the watchdog then reset (`/mnt/data/q2-stall`, system.c `stall_write`, [internals](internals.md#watchdog)), and removes them; an unexpected 0 or 143 leaves it for the next boot to append.

`S90play` sets `kernel.print-fatal-signals` before demo's first start (stock's kernel, 5.10.21, has it). The kernel then logs every register (`show_regs`) when a signal ends demo or one of its helpers, and the crash log's `dmesg` tail has them after the fault's own lines, which give only the address, `epc` and `ra`: enough to say where demo stopped, not what it was given. In a fault inside a routine, the saved registers are that routine's working values.

It also sets three of the kernel's memory limits there. `vm.dirty_background_bytes` (2 MB) starts writing files out to the card early, and `vm.dirty_bytes` (8 MB) makes a program that writes faster than the card wait. A download therefore can't build up a long queue of writes that the playing song's reads then sit behind. `vm.watermark_boost_factor` (0) stops the kernel freeing far more memory than was asked for after the Wi-Fi driver's larger allocations. They apply to everything that writes to the card until the Q2 restarts, apps included.

And it sets `fs.protected_symlinks` and `fs.protected_hardlinks` (stock leaves the kernel's default, off). `/tmp` is shared by root's programs and the card apps that run without root. With these on, a link there is followed only by the user who made it, or by anyone when root made it, and a program can give a second name only to a file it owns or may write ([card apps](internals.md#card-apps)).

demo runs with its stderr appended to `/tmp/q2-demo.err`, in RAM. Stock starts `rtk_hciattach`, `wifi_connect.sh`, `wpa_supplicant` and `udhcpc` from demo with `system()`, so they inherit the descriptor, and the reasons they give for failing (`rtk_hciattach`'s sync and firmware errors, for one) land there instead of on the serial console nobody reads. A loop in the hook empties the file once a minute if it has grown past 512 KB (`O_APPEND` keeps demo writing at its end, as the dev log's does); the crash log takes its last 60 lines as `== stderr`, and an empty section means it said nothing. Each line of the log ends after a `://`, as is a stream's address in what the player says of one it couldn't open: it can hold a login, and the log goes to the card and into bug reports. stdout stays on the console as stock's: a file would block-buffer it, and how much of it there is has not been measured. `--dev` builds take both to `/tmp/q2-demo.log` instead, a link into a tmpfs of its own ([remote.md](remote.md#log)).

Bluetooth survives the hand-over: demo starts `rtk_hciattach`, `bluetoothd` and `bluealsa` with `system("... &")`, so none is demo's child and the headphones stay connected. Wi-Fi goes off ([Rockbox](#rockbox)), but `8733bs` stays loaded: it also holds Bluetooth's power line (`gpio_bt_dis_n`, `module_driver/rtl8733bs.sh`). Rockbox opens bluez-alsa's `bluealsa` PCM (the most recently connected device, through `plug` for its rate and format) whenever it opens, and the DAC otherwise ([q2-rockbox](https://github.com/DiamondBond/q2-rockbox), `shanlingq2_codec.c`). bluealsa is Q2 Pod's, so AirPods keep its 48 kHz AAC fix ([internals.md](internals.md#bluetooth-aac)). When Rockbox exits, demo starts afresh and sets Bluetooth up again. Rockbox's volume is pcm-alsa's software mixer alone, so before the hand-over `ringnav_hand_over` sets the headset's AVRCP absolute volume to the Maximum volume limit (`btctl_transport_set_volume`); left at the Q2's volume it would cap Rockbox's. demo syncs the headset back to the Q2's volume once it starts again.

After Rockbox exits, the hook stops `bluetoothd`, `bluealsa` and `rtk_hciattach`, removes `/tmp/rtk_init_success` and `/tmp/bt_startup`, and drives `PD20` to `output0` before demo starts. Stock `closeBluetooth` supplies the daemon, Realtek readiness and GPIO steps: demo's `openBluetooth` drives the same pin high and starts the helpers again. The external BlueALSA also creates `/tmp/bt_startup` when it acquires `shanling.bluealsa`; demo normally consumes it, but a handover during asynchronous startup can leave it behind. Clearing both markers prevents the next startup from accepting the previous helpers' readiness. The cleanup runs inside `app()` for both entry paths, after recording Rockbox's exit status. It leaves the shared radio module loaded and preserves the saved Bluetooth preference and pairings. It adds no delay, as stock's Off has none.

## Custom boot logo

### From the card

Put your logo on the microSD card as `/.q2/boot/boot-logo.jpg`. Q2 Pod also recognises the old `/Q2Pod/boot/boot-logo.jpg` and moves it on mount when the destination is free. While Q2 Pod is running, it checks the file on each card mount (including startup and leaving USB storage mode) and copies it to `/mnt/data/boot-logo.jpg`, through a synced temporary file and rename; the splash is drawn before the card is read, so the new logo shows from the next power-on after synchronization. Booting directly into Rockbox does not import a new card logo; start Q2 Pod once first.

- **Size: 320x375, stored turned 90° clockwise as the stock splash is, or upright at 375x320**, which Q2 Pod turns itself with the Q2's own `ffmpeg` (killed after 10 s, `FF_WAIT_MS`: the current logo stays and nothing is shown, as the file was not refused).
- **Format: 8-bit, three-component baseline JPEG, at most 512 KB** ([Making a logo that works](#making-a-logo-that-works)).
- A file that doesn't qualify shows "Boot logo must be a 320x375 JPEG", and one that can't be saved "Could not save boot logo"; either way the current logo stays. `logo_poll` clears the failure before its toast: the toast's dialog runs the UI loop, which polls again, so a failure still set would toast inside each toast until the watchdog restarted the Q2, at every boot.
- A refused file is reported once, not at each power-on or mount. A changed file, or a good logo or none in between, is reported again. To see it again, remove the file for one mount or save it again.
- Removing the file from the card deletes `/mnt/data/boot-logo.jpg` at the next mount while Q2 Pod is running; the following power-on shows the built-in splash. The copy goes only when the card is mounted and its file answers as missing (`ENOENT`); any other error, or a card taken out during the check, keeps it. Linux's FAT driver skips a folder block it can't read and then answers the file as missing, so a read error inside the card's `Q2Pod` or `boot` folder can still remove the copy.

### In a build

Every build replaces the built-in splash with `assets/boot-logo.jpg`. Pass another 320x375 JPEG with `--logo` to use your own:

```sh
python3 tools/build.py 'Q2 Firmware V1.39.zip' --out /tmp/q2-logo --logo my-logo.jpg
```

Flash `/tmp/q2-logo/update.tar` the normal way: copy it to the root of the microSD card, then **System settings → System Update → TF card update**. The update keeps the scroll-wheel patch, and **About** still shows the build on its **CFW. Version** row (`VERSION` in `tools/build.py`).

### Light Mode

On Q2 Pod 2.0.5 and later, a selected card theme can request the dark built-in splash with `boot dark` in `theme.txt`. The boot script reads the installed copy before the card mounts. This leaves Light Mode and its Auto schedule unchanged. A custom boot logo still takes priority.

From 2.1.4, if the selected theme has only one palette, the built-in splash follows its page colour. This includes an older dark or light download whose matching theme now ships both modes together. An explicit `boot dark` still wins. With both palettes installed or no page colour, the splash follows the saved Light Mode setting.

The default logo also ships `assets/boot-logo-light.jpg`, the same logo inverted (dark lettering on white), as `release/assets/default/raw/images/xx/logo-light.jpg`. While `/mnt/data/config.ini` has `LIGHT=1`, or `LIGHT=2` and the clock in the saved time zone is between `LIGHTFROM` (inclusive) and `LIGHTUNTIL` (exclusive), by default 07:00 to 19:00 ([Light Mode](ipod.md#light-mode)), the splash hook shows it instead of the built-in one, so a power-on after turning Light Mode on or off matches it. A card logo still wins, and a build with a custom `--logo` ships no light twin and shows its logo in both modes. The boot shell has no `TZ` (only the player sets it, [Clock](internals.md#clock)) and the RTC holds UTC, so for `LIGHT=2` the hook sets `TZ` from `SYSSET TIMEZONE`, the same index and names as the player (`TIMEZONES` in `tools/build.py`); a missing or unknown index reads as the player's does, index 22, Shanghai (`config_init`). ponytail: the hour is only as right as the RTC, so a clock that was never set can pick the other logo, until it is set. To regenerate it from the default:

```sh
magick assets/boot-logo.jpg -negate -colorspace sRGB -type TrueColor -strip -interlace none \
  -sampling-factor 4:4:4 -quality 92 assets/boot-logo-light.jpg
```

<a id="startup-animation"></a>

## Startup Screen

1. Create a folder called `bootanimations` at the root of the microSD card. Put a JPEG, PNG or MP4 directly in it, for example `/bootanimations/sunrise.jpg`.
2. Open **System settings → Appearance → Startup Screen**. The row appears when the folder contains a supported file or you have a custom screen saved. The picker lists **Default** and up to 32 files sorted by name. It skips hidden files, subfolders and names of 96 bytes or more.
3. Pick a file and wait for **Startup screen saved**. The Q2 needs 5 MB free in internal storage. If the save fails, the previous screen stays in place.

The Q2 keeps its own copy. To restore the usual logo, choose **Default**, even if you’ve removed the card or deleted the original file. Older GIFs and saved frame sequences no longer play.

### Pictures

Use an upright **JPEG or PNG** up to **720 × 540 pixels** and **2.5 MB**. The Q2 crops the centre to fill the display. For an exact fit, use **375 × 320**. A still replaces the splash without adding a playback delay.

### Video

GIFs don't play. Use an MP4 that meets all of these limits:

- **Format:** H.264, with no audio track
- **Dimensions:** exactly 376 × 320 pixels, upright
- **Length:** 5 seconds or less
- **Frame rate:** 25 fps or less
- **File size:** 1 MB or less

This [FFmpeg](https://ffmpeg.org) command makes one from a video or GIF. It takes the first five seconds, crops the picture to fill the screen and removes audio. Replace `input.mp4` with your file. To start 12 seconds in, add `-ss 12` before `-i`.

```sh
ffmpeg -i input.mp4 -t 5 -an -vf "scale=376:320:force_original_aspect_ratio=increase,crop=376:320,fps=25,format=yuv420p" -c:v libx264 -profile:v baseline -preset slow -crf 24 -maxrate 1200k -bufsize 1200k -movflags +faststart clip.mp4
```

If you use another editor, export a single, unfragmented file. The Q2 ignores rotation metadata and drops the rightmost column to fit its 375-pixel screen. Any opening delay counts towards the five seconds.

The first frame replaces the splash. The clip plays on each start, including restarts after an update or a settings change. Q2 Pod or your **Boot to** app starts when playback finishes or after a seven-second timeout. **Reduce Motion** skips the clip and its first frame. A selected still picture stays visible. Holding Play/Pause at power-on still starts Q2 Pod for that session.

## Making a logo that works

- **Orientation: rotate upright artwork 90° clockwise before fitting it.** The stock JPEG is stored sideways because of the framebuffer orientation. The supplied logo therefore reads sideways in the stored JPEG and appears upright on the device. The card also takes an upright 375x320 JPEG and turns it for you.
- **Canvas: exactly 320x375 pixels, black.** `display_logo` does not scale the image. Fit the rotated artwork within both dimensions, preserve its aspect ratio, and centre it horizontally and vertically without cropping. The build rejects any other size, and the card any other than 320x375 or upright 375x320.
- **Format: 8-bit, three-component baseline JPEG (RGB/YCbCr).** No PNG, alpha, grayscale or CMYK. The stock renderer assumes three decoded bytes per pixel; the builder rejects incompatible frame headers.
- **Keep it small.** On the card, at most 512 KB. In a build, JPEG data barely compresses, and the repacked rootfs must leave `ROOTFS_FREE_MIN` of the stock image's 50,688,000 bytes unused ([Free space](building.md#tests)); a custom logo counts toward it. If the build fails with `Repacked rootfs leaves … bytes of stock size free` or `Repacked rootfs exceeds stock size`, re-save at lower quality.

The default is an outlined URW Gothic Book wordmark on black, in warm off-white (#F2F2F0), about 140x72 pixels. The Q keeps its sweeping tail, while the 2 is widened for a balanced base. Below it, widely spaced POD in muted warm grey (#BDBDB8) has a tiny centre button inside the O, a subtle reference to the Q2's click wheel. The group is centred at about 47% of the screen height, because perfect centring looks low. There are no gradients or glows. All lettering is converted to paths, so no fonts are required to render it. Its upright source is `assets/boot-logo.svg` (375x320). To reproduce the firmware JPEG with librsvg and ImageMagick:

```sh
rsvg-convert -w 1500 -h 1280 assets/boot-logo.svg | \
  magick png:- -resize 375x320 \
  -rotate 90 -colorspace sRGB -type TrueColor -strip -interlace none \
  -sampling-factor 4:4:4 -quality 92 assets/boot-logo.jpg
```

To check what landed in the image:

```sh
unsquashfs -cat /tmp/q2-logo/rootfs.squashfs release/assets/default/raw/images/xx/logo.jpg | sha256sum
sha256sum my-logo.jpg
```

## Notes

- Only `rootfs.squashfs` and the kernel are shipped in `update.tar`; the bootloader is untouched. Anything displayed before Linux starts is not affected.
- `manifest.json` records the logo's SHA-256, and identical inputs (including the logo) still produce an identical `update.tar`.
- The splash is only shown while the app starts, so a logo you dislike is cosmetic: remove it from the card, or flash a corrected update to replace a built-in one.
