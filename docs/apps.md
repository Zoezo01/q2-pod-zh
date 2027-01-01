# App API

<a id="apps-and-games"></a>
<a id="apps"></a>
<a id="games"></a>

For apps to install, browse the [app catalogue](app-catalogue.md#apps) or [games](app-catalogue.md#games).

Start with [a working app](../CONTRIBUTING.md#adding-an-app) and the [design guide](design.md). Q2 Pod reads a small manifest from the card, publishes the features it supports and can draw your menus in the listener’s theme. This reference covers ordinary card apps and games. [Theme packages](../CONTRIBUTING.md#listing-a-theme) have their own format.

## Package an app

For a repository named `q2-example`, use the id `example`. Use 1 to 15 lower-case letters, digits or hyphens. Choose an unused id. The Q2 keeps a few for its own folders and temporary files, `player`, `playing`, `bt` and `log` among them, and `tools/check_app.py` refuses those. The id determines the card folder, executable, temporary files and update history, even if the GitHub owner changes.

```text
.example/
    q2-example
    q2app
    run
```

Put the folder at the root of the ZIP. A menu app that works offline and appears under **Library → Apps** can start with this `q2app`.

```ini
name=Example
row=library
wifi=0
```

Use one `key=value` per line. The scanner reads the first 510 bytes. Keep the manifest within that size and put mutable preferences elsewhere.

| Purpose | Keys and behaviour |
| --- | --- |
| Storage | Set `relocatable=1` only if the launcher, helpers and saved data work from either app directory. Without it the app stays at the root. |
| Placement | `row=streaming` (default), `library`, `games` or `network`. A game defaults to Games. `hidden=1` omits the row. |
| Menu | `name=` sets the title, `search=` the search hint, `qr=1` opens a pairing page and `stop=0` hides Stop. |
| Startup | Omit `wifi` for on-demand network use. `wifi=0` means offline. `wifi=1` follows the Wi-Fi link. `bt=1` follows Bluetooth and takes precedence. `needs=a,b` lists up to four dependency ids. |
| Text input | An input app with `root=1` and `typing=1` can send [keystrokes to the open keyboard](internals.md#card-keyboard-input). |
| Playback | `source=1` with optional `seek=1` for your own audio, `player=1` to follow and control the player, `more=<op> <title>` for your queue’s menu, `goto=1` for album and artist actions, `favdir=` for synced favourites. |
| Full screen | `game=1` launches the executable directly. `audio=1`, `audio=2` and `gameview=1` affect sound and keys. `takeover=1` exits the player and runs your executable as root. |
| Services | `lang=1` identifies a language pack. `scrobble=0` excludes your songs from scrobbling. `secrets=1` with `root=1` can manage scrobbling credentials. |

See [manifest, icons and launcher details](internals.md#card-app-manifest) and [scrobbling](internals.md#scrobbling).

### App directory

Keep shipping `.example/` at the root of the ZIP. With `relocatable=1`, the Store installs a new app in `.q2/apps/example/`. For an upgrade it stops the old app, updates it in place and moves its whole folder before restarting it. A compatible manual install moves on the next mount. Keep the same id so shortcuts, boot selection and dependencies still work.

Q2 Pod sets `Q2_APP_DIR` to the absolute directory when starting a launcher, game or takeover app. Use it for assets, saved files and helpers. On older firmware a shell launcher can find its own directory from `$0`.

```sh
if [ -z "$Q2_APP_DIR" ]; then
    Q2_APP_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd) || exit 1
    export Q2_APP_DIR
fi
```

## Start and stop

- The player waits for `/bin/sh "$Q2_APP_DIR/run"` on the UI thread. Return immediately if the loop already runs. Otherwise start it in the background and do slow work there. Games and takeover apps launch `q2-example` directly.
- Write the loop’s decimal PID to `/tmp/q2-example`. On TERM, stop child processes, release audio, finish writes, close card files and remove the PID file last. USB storage waits up to three seconds for all apps together. It ends a running game or screen row the same way, and kills one still there after that. An update or removal waits up to 20 seconds. Keep shutdown short enough for USB storage.
- Write status to `/tmp/q2-example.state` by renaming a complete temporary file. Set `hold=1` only while you need to prevent standby and auto power-off. Clear holds when work ends. Expect temporary files to disappear on reboot.

## Menus and compatibility

Serve [Q2SPOT/1](librespot.md#browsing-protocol-q2spot1) on the Unix stream socket `/tmp/q2-example.browse.sock`. The first operation is `menu`. Echo the request number and close after one reply. Use tabs between fields and a newline after each line. The limits are 8 KiB per request, 64 KiB and 50 rows per reply, and 15 seconds to answer.

Read `/tmp/q2-addon.caps` as a set of whitespace-separated words. Match whole words, in any order. A missing file means no optional features. Keep the basic menu usable on older firmware. For example, choose the reply message for the same list of albums like this.

```python
def album_message(caps, selected):
    if "covers" not in caps:
        return ""                         # ordinary list
    if "coverat" in caps:
        return f"covers {selected}"       # zero-based row
    return "covers"                       # open at the first album
```

Q2 Pod draws Cover Flow using the current theme. Send usable titles and actions for the list too. The [wire format](librespot.md#browsing-protocol-q2spot1) includes image names, cursors, escaping and row fields.

| Capability words | What to use |
| --- | --- |
| `pages`, `window`, `sections` | Fetch successive pages, move between windows with a `page` row, or group top-level lists into tabs. |
| `art`, `covers`, `coverat` | Row JPEGs, Cover Flow and the initial cover. |
| `progress`, `sort`, `field`, `fieldtext`, `switch`, `options` | Progress in thousandths, sort choices, text input, initial text, toggles and an action menu. Fall back to text and ordinary actions. |
| `wifi`, `network`, `bt`, `wifiplay`, `wifihold` | Follow a link, place a Network row, follow Bluetooth, keep Wi-Fi during playback with `wifiplay=1` on a Wi-Fi service, or request `wifi_hold=1` in status. |
| `bar`, `needs`, `secrets`, `cjkcustom` | Status icon, dependencies, scrobbling credentials and a custom CJK fallback font. |
| `library`, `places`, `sleep`, `eq` | Request a scan or playlist import, restore playback positions, set a sleep timer or control EQ via `.library`, `.places`, `.sleep` and `.eq`. |
| `dsp` | Read or change [Playback DSP](#playback-dsp) through the same `.eq` file. |
| `playlist`, `urls`, `playkept`, `wake`, `now`, `playing` | Start a playlist or URL queue, leave an unchanged `.play` in place, wake a local relay, track a URL queue through `.now` or read the current card path from `/tmp/q2-playing`. |
| `more`, `goto`, `fav` | Your queue’s menu, album and artist navigation, and favourite changes. |
| `source`, `nowplaying` | Supply audio and open your source’s Now Playing page from an action. |
| `player`, `playernow`, `input` | Control the Q2’s player, open its Now Playing page from an action or send input. |
| `typing` | Send printable ASCII and editing keys to the active text box. |
| `game`, `screen`, `gameview`, `seen`, `dim`, `takeover` | Full-screen game, full-screen row, media keys and Now Playing, external input activity, dimming and [takeover](boot.md#apps-that-take-over-the-device). |
| `audio`, `audio2`, `volume` | Own the output, request it temporarily, or control game volume. |

[Menu examples](internals.md#app-menus) and [capability details](internals.md#app-capabilities) describe the individual requests and replies.

## Playback DSP

Check for `dsp` in `/tmp/q2-addon.caps`. With only `eq`, keep using the existing EQ commands. A DSP request leaves the EQ curve and switch, hardware gain and volume alone.

While your app runs, write a temporary file and rename it to `/tmp/q2-<id>.eq`. Use a fresh sequence of 1 to 23 ASCII letters or digits on the first line, followed by a newline. Put `dsp get` on the second line to read all five settings, or `dsp set` with one or more space-separated choices to change them. This request widens the sound and leaves both headphone settings alone.

```text
a17
dsp set width=115 smart=on dynamics=low
```

Wait for the matching sequence in `/tmp/q2-<id>.eq.done` before sending another EQ or DSP request. The player polls every 500 ms. Both DSP commands return the current settings, including any choices you omitted. In this example Crossfeed was already on Medium.

```text
a17 ok
dsp width=115 smart=on dynamics=low crossfeed=medium surround=off
```

| Key | Accepted values |
| --- | --- |
| `width` | `50` to `150` in steps of 5. Normal stereo is `100`. |
| `smart` | `off`, `on`, `auto`. On uses `width` above 100%. Auto follows the music and uses the listener’s Auto Width Bias for the active mix. In Auto, `width` reads and sets the manual percentage for later. |
| `dynamics` | `off`, `auto`, `low`, `high` |
| `crossfeed` | `off`, `low`, `medium`, `high`. The level is remembered while Surround plays. |
| `surround` | `off`, `on`, `paused`. Paused requires a nonzero Crossfeed level. |

Crossfeed and Realistic Surround take turns. Setting a Crossfeed level pauses Surround if it was on. An explicit `surround=on` wins even if the request also sets a level. Use `surround=paused` to restore a pair with Crossfeed in front. Turning off the selected effect resumes the other if remembered.

All modes share `width` and `smart`. First activation defaults to Spatial with `smart=auto` and `dynamics=auto` unless the listener has saved other choices. Selecting Studio or Spatial sets `smart=auto` and keeps the manual percentage. Selecting Presets → Off keeps the Smart Width and Dynamics settings and still reports `surround=on` while DSE is active. Until a percentage is saved, `width` is 130 in Spatial and 115 elsewhere. Studio selects `dynamics=off`. Spatial selects `auto` unless its own saved level is `off`. When DSE is off or paused, it uses a separate Dynamics level. Explicit values in an app request override the defaults.

Send changes when the listener confirms them in your app. Saving a change rewrites the Q2’s settings file. Changes persist across restarts and apply across outputs, even with EQ per Output enabled. The reply describes the controls. Playback still follows the [output and bypass rules](internals.md#crossfeed), and an app playing its own preview handles its own processing.

An error is one line, `<seq> error <reason>`. An unknown key, duplicate key, invalid value or extra line rejects the whole request. While either width slider is open, the player rejects requests that set `width`, select or leave `smart=auto`, change the active room or switch Surround in or out. Reads show the manual width preview. In Auto the reported percentage remains the saved manual width. A storage error can leave some changes in place. Send a fresh `dsp get` to check before retrying.

## Audio ownership

- **Player queue.** Let the player handle playback when possible. Write a new sequence number and a path to `/tmp/q2-example.play` by rename. On firmware without `playkept`, remove stale requests before restarting your app.
- **Own audio.** With `source=1`, serve the control datagram socket `/tmp/q2-example.sock` and report playback in `.state`. On `s`, stop playback and release the device promptly. If you drive the device yourself, close it before reporting paused. The player waits up to 1.5 seconds. See [Now Playing sources](internals.md#now-playing-sources).
- **Games.** Leave music playing by default. Use `audio=1` for exclusive sound or `audio=2` to request it as needed. For the latter, write `game` to `/tmp/q2-example.audio`, wait for the output arguments, close the device before returning it with `music`, and release it on exit. See [game and screen behaviour](internals.md#card-app-manifest).

## Preserve personal files

An update replaces each file its ZIP supplies. **Keep user data out of every release.** Create `.example/userdata/` on first use for settings, logins, downloads and saves. Ship defaults under `.example/defaults/` and copy them only when no saved value exists. Build from a clean staging folder. Never zip an installed copy.

For an existing app, keep omitting its old personal paths, even after moving data. A listener can skip versions. Test an upgrade with saved settings and a signed-in account, then check both after restarting. **Remove** deletes the app folder, including personal files. Declare any extra folder removed through `removes=` in the app’s documentation.

Run the [local checker](../tools/check_app.py) from a Q2 Pod checkout before publishing. Give each additional personal path relative to the app folder, one `--keep` per file or folder.

```sh
python3 tools/check_app.py q2-example example.zip
python3 tools/check_app.py q2-example example.zip --keep profiles --keep old.ini
```

The checker reads the ZIP without running the app. It checks the layout, launcher, manifest size and unpacked size. It also unpacks every file in memory and refuses a ZIP with a damaged or encrypted one, or a name that a FAT32 or exFAT card can’t store. It rejects `userdata`, `settings`, `login`, `credentials`, `token` and `tokens` at the top of the app folder, including extensions, and the paths you give it. Matching ignores case. **`--keep` only checks the ZIP.** The installer has no list of these paths. Review other files for personal data and test the app on a Q2.

## Publish and disclose access

Publish the package as the first ZIP of a full GitHub release with a new tag each time. Follow the [listing steps](../CONTRIBUTING.md#adding-an-app). The App Store shows the GitHub owner below the name. Link to the same repository in the listing and explain what the app stores, reads on the card and sends off the device.

All apps share the card. If the checker reports `root=1` or `takeover=1`, state in the listing and release notes that the app runs as root, why it needs that access and what it changes. See [app trust and listing withdrawal](../SECURITY.md#card-apps-are-trusted-code).
