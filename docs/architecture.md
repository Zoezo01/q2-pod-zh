# How Q2 Pod works

Q2 Pod patches the Shanling Q2's firmware. Shanling's `demo` still runs the interface, `hciplayer` still plays the music, and the kernel stays byte-for-byte the same. Q2 Pod adds code at specific points in those programs and changes the assets they load.

For a particular change, [find its code and tests](../CONTRIBUTING.md#find-the-code-and-tests). For a stock address, a limit or the reason behind a workaround, see [firmware internals](internals.md#find-a-subsystem).

## From stock ZIP to player

```mermaid
flowchart LR
    zip["Shanling V1.39 ZIP"] --> check["Verify and unpack"]
    check --> root["Patch the root filesystem"]
    c["C and MIPS assembly"] --> payload["Compile and link"]
    payload --> root
    ui["UI assets and themes"] --> root
    libs["Rebuilt components"] --> root
    root --> verify["Check size, metadata and hashes"]
    verify --> tar["update.tar"]
```

1. [`tools/build.py`](../tools/build.py) checks the [stock ZIP hash](building.md#requirements). A correct address in one release can point at unrelated code in another. Porting to a new base means [finding and verifying the patch sites again](rebasing.md).
2. The builder compiles the payload for MIPS. A **hook** redirects a call in the stock program into that code. A **trampoline** lets the hook call the original function. [Hooks](internals.md#hooks) maps the entry points. [`patch/offsets.inc`](../patch/offsets.inc) supplies layout constants to both the payload and its test doubles.
3. [`tools/ipod.py`](../tools/ipod.py) edits the UI assets recorded in [`patch/ipod.json`](../patch/ipod.json). [`tools/theme.py`](../tools/theme.py) builds theme data. The [third-party build](third-party.md) supplies replacement libraries and programs under their stock names.
4. The repacked root filesystem must fit the stock partition with room to spare. A build leaves a `manifest.json` beside `update.tar`. The emulator checks the manifest against the current sources, so rebuild after changing the payload.

At [boot](boot.md#boot-sequence), `S90play` starts `/release/bin/demo` in the usual case. An app selected under **Boot to** can run first. [Development builds](remote.md) also start the remote control service.

## Follow a wheel turn

```mermaid
flowchart TD
    event["Wheel or button event"] --> gate{"Can this window handle it?"}
    gate -->|No| stock["Leave it to the stock UI"]
    gate -->|Yes| pane["Find the active list or dialog"]
    pane --> row["Move the logical selection"]
    row --> scroll["Scroll and rebind visible rows"]
    scroll --> paint["Draw the selected row in the active theme"]
```

The stock UI toolkit, **AWTK**, reuses a small set of widgets to show a long list. The third visible widget can represent a different song after a scroll. Selection belongs to the logical row. A handler that holds on to a widget while scrolling can act on the wrong song.

- **The wheel does nothing.** Check the [supported windows and panes](internals.md#supported-screens-and-panes) and [`contexts.inc`](../patch/contexts.inc) before changing [wheel movement](internals.md#wheel-movement).
- **Centre opens the wrong row.** Follow [selection](internals.md#selection) across the scroll, then check [Centre handling](internals.md#centre-button).
- **Centre opens the right row but another one lights up.** Start with [row layout](ipod.md#rows) and [painting](internals.md#drawing). Check [theme data](internals.md#themes) before changing a shared painter.

## Follow an album into playback

| Stage | Who owns it | What to watch |
| --- | --- | --- |
| Scan | [`library_scan.c`](../patch/library_scan.c) works with stock's card walk. | The quick scan compares size and time with `/mnt/data/q2-scan`. If the stored meaning of a tag changes, review `SCAN_VERSION`. |
| Browse | [`library_query.c`](../patch/library_query.c) scopes queries. [`library_lists.c`](../patch/library_lists.c) supplies rows. | A file can play from Folder while [excluded from the Library](library.md). Check which view produced the list. |
| Queue | Stock owns the queue. [`playback.c`](../patch/playback.c) handles traversal and [`queue_menu.c`](../patch/queue_menu.c) handles actions. | Two occurrences of the same track have different queue indices. Test duplicates, skips and the natural end of a track separately. |
| Sound | `hciplayer` decodes the track. [`peq_player.c`](../patch/peq_player.c) connects the [EQ](internals.md#parametric-eq) to its filter chain. | The [EQ screen](../patch/peq_ui.c) and the audio filter run in different programs. Check the active output and format when reproducing a sound problem. |
| Screen | [`now_playing.c`](../patch/now_playing.c) updates Now Playing. [`resume.c`](../patch/resume.c) handles saved positions. | The displayed track can also come from a [card app](internals.md#now-playing-sources). Establish which source is playing first. |

## Where an app fits

The firmware owns music playback and the shared interface. A separate app lives on the card under `/mnt/mmc/.<id>/` or `/mnt/mmc/.q2/apps/<id>/`. The [App Store](internals.md#q2-shelf) installs a release. The [app host](internals.md#card-apps) discovers the files and reads [`q2app`](internals.md#card-app-manifest) to decide where to show the app and how to run it.

For a menu, the app returns rows over [Q2SPOT/1](librespot.md#browsing-protocol-q2spot1) and the firmware draws them. The app can check `/tmp/q2-addon.caps` before using an optional feature. Keep service-specific behaviour in the app's repository. A new firmware capability must make sense for other apps too.

## How to check a theory

A [host test](building.md#firmware-tests) can replay a list selection with stock functions stubbed out. The [MIPS suite](building.md#tests) runs the built hooks against stock code with simulated UI services. A Q2 answers questions about real audio, input timing and hardware. [Choose a check](building.md#choose-a-check) for the part you changed.

### Example investigation · an installed app has no row

Start from the symptom. If the app is missing from the store, follow the [catalogue reader](internals.md#q2-shelf). If installation succeeded but there is no row in the player, follow discovery in [`patch/addon.c`](../patch/addon.c).

1. `slots_read` checks the dot folder's id, reads `q2app` and checks for the executable. The manifest alone doesn't make the app present.
2. `addon_scan` skips absent and hidden apps. Check `hidden`, `row` and `game` in the [manifest](internals.md#card-app-manifest) before investigating how the page paints.
3. [`test_addon.py`](../test/fw/test_addon.py) supplies a simulated card. Reproduce the folder layout there and check which rows the scan returns.

With the repository graph available, the same investigation starts with these queries. The graph locates the code. Verify the condition against the current checkout and its tests.

```sh
graphify query "addon_scan slots_read card apps"
graphify path "addon_scan" "slots_read"
graphify explain "slots_read"
```

To run two discovery checks without a stock ZIP, use

```sh
python3 -m pytest test/fw/test_addon.py -k 'dot_folder_with_a_valid_id or scan_finds_apps_by_name'
```
