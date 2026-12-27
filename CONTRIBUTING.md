# Contributing

[Report a bug](#reporting-a-bug) · [Make a card app](#adding-an-app) · [List a theme](#listing-a-theme) · [Change the firmware](#changing-the-firmware) · [Find the code and tests](#find-the-code-and-tests)

Q2 Pod's firmware is a music player. Other features belong in card apps with their own repositories. For the big picture, see [How Q2 Pod works](docs/architecture.md).

## Reporting a bug

[Open an issue](https://github.com/DiamondBond/q2-pod/issues/new/choose) and include the following.

- the **CFW. Version** row from **System settings → About**
- what you did, what you expected and what happened
- the output in use (wired, Bluetooth with the codec, or USB), for sound problems
- `q2-crash.log` from the card's root, if there is one, and `q2-crash.log.1` and `.2` beside it (the two before it)

Ideas go in a feature request issue, not on Discord. Security problems go through [SECURITY.md](SECURITY.md), not an issue.

## Adding an app

Read the [App API](docs/apps.md) and the [app design guide](docs/design.md). Choose an existing app that uses the same kind of interface.

- **Menus Q2 Pod draws** (lists, search, actions, settings rows, in the user's theme): [Mixtape](https://github.com/DiamondBond/q2-mixtape) in C; [Deck](https://github.com/DiamondBond/q2-deck) and [EQ Studio](https://github.com/DiamondBond/q2-eq-studio) in Go, which add a phone page through a QR code.
- **Logging in to an online service:** [Plex](https://github.com/lampsonlnguyen/q2-plex), and [Vault](https://github.com/js-surya/q2-vault) to keep the login sealed on the card.
- **The whole screen:** [Videos](https://github.com/DiamondBond/q2-videos) keeps Q2 Pod's menus and plays on the framebuffer; [Buddy](https://github.com/DiamondBond/q2-fidget) and [Groovebox](https://github.com/DiamondBond/q2-groovebox) draw everything themselves; [Emu Hub](https://github.com/lampsonlnguyen/q2-emuhub) runs emulators. The games in [`sources.list`](sources.list) work this way too.

Once the app [passes the listing checks](docs/design.md#8-before-you-ask-for-a-listing), open a pull request with just two changes.

1. Add `owner/repo Name` to [`sources.list`](sources.list). Put a game under `[Games]` and other apps above it.
2. Add the matching row to [`docs/app-catalogue.md`](docs/app-catalogue.md). Describe what the app does on the Q2.

Run the [full checks](docs/building.md#choose-a-check) or say in the pull request why you couldn't. The [App Store](docs/internals.md#q2-shelf) reads the release's first zip. Give every release a new version tag so the Q2 can recognise updates.

## Listing a theme

Themes live in one repo, [q2-pod-themes](https://github.com/DiamondBond/q2-pod-themes), the only one the App Store's **Themes** tab reads. A theme's pull request goes there, not to [`sources.list`](sources.list) or this repo, with:

- the theme's folder, `themes/<id>/`: `theme.txt` and the files that repo's [FORMAT.md](https://github.com/DiamondBond/q2-pod-themes/blob/main/FORMAT.md) names, `LICENSE.txt` among them when the theme holds a font or copies another project's files;
- a screenshot for the review, `screenshots/<id>.png`;
- its line in `themes.list`: `id  version  level  Name`, the fields two or more spaces apart, never a tab. The version and the name are its `theme.txt`'s, and the level is the highest [level](https://github.com/DiamondBond/q2-pod-themes/blob/main/FORMAT.md#levels) of anything the theme holds: a Q2 whose firmware draws fewer levels leaves the theme off the tab, so a theme never half-applies.

The id is the folder's name: lower-case letters and digits in words joined by single hyphens, at most 15 bytes, such as `my-theme`. The Q2 skips a line whose id is one of its own card folders, `coverflow`, `downpic`, `q2`, `sldp` and `tidal`, or of its own files in `/tmp`, `art-file`, `bt`, `log`, `player`, `playing` and `scan-file`. The version is a whole number of at most 7 digits. Run `python3 tools/check.py` in that repo before the pull request: it checks every theme and `themes.list` with Q2 Pod's own reader, built from a checkout beside it (`--firmware PATH` for another), and needs a C compiler, binutils and fontTools.

Each version is a release of that repo, tagged `<id>-<version>` with the asset `<id>.zip`, the address the Q2 builds from the list line. `tools/pack.py` makes the zip: the folder's files under `Q2Pod/themes/<id>/`, the only folder the Q2 unpacks, 1 MB at most in all. The Q2 installs it only when that `theme.txt`'s `version` line, in its first 510 bytes, is the list's. So a change to a theme is a new version, in `theme.txt` and `themes.list` both, released under its own tag: a theme changed under the same version never shows **UPDATE** on a Q2 that has it.

## Changing the firmware

1. [Find the code and tests](#find-the-code-and-tests), then [choose a check](docs/building.md#choose-a-check). Include what you tested and any checks you couldn't run in the pull request description.
2. Try it on a Q2 if you can. A `--dev` build installs over any other and starts [`q2remote`](docs/remote.md) for screenshots and input over Wi-Fi. Without a Q2, [Q2 Emulator](https://github.com/bryanmario/q2-emulator) boots the firmware itself under QEMU (Windows for now), so the build's own screens, lists and navigation run from an `update.tar` and a card folder, with touch, the wheel and the buttons. It has no sound, a track doesn't play on, Bluetooth finds nothing, and its speed isn't a Q2's.
3. Run `./tools/format.sh`. It formats every tracked C file; CI fails a pull request whose C it would change (`tools/format.sh --check`), with clang-format 23 (`pip install clang-format==23.1.5`).
4. Add a line for anything a user would notice under the top version in [changelog.md](docs/changelog.md), in plain words: what changed, not how. Don't change `VERSION`.
5. Explain how a fix works, and anything it doesn't cover, in [internals.md](docs/internals.md) and the code.

A comment or doc line starting `ponytail:` marks a deliberate shortcut: it names the limit (a case left out, a cost, a guess about stock) and what would lift it, such as `ponytail: the touch is polled per tick, so a tap shorter than a tick is missed; ending it on the pointer's own down event would catch every one`. Write one wherever you leave such a limit, so it can be found again.

Commit titles are `area: what changed`, such as `audio: a skip on Bluetooth no longer crackles`. Keep one change per pull request.

### Find the code and tests

Use these as starting points. A focused test gives quick feedback while editing. The [full check](docs/building.md#choose-a-check) also exercises the built firmware.

| Change | Start reading | Focused tests |
| --- | --- | --- |
| Wheel, selection or Centre | [Input and panes](docs/internals.md#supported-screens-and-panes) · [`navigation.c`](patch/navigation.c) | [Navigation](test/fw/test_navigation.py) · [Lists](test/fw/test_nav_lists.py) |
| Theme or painter | [Layouts](docs/ipod.md) · [`theme.py`](tools/theme.py) · [`card_theme.c`](patch/card_theme.c) | [Painters](test/fw/test_nav_painters.py) · [Card themes](test/fw/test_card_theme.py) |
| Library scan or missing tracks | [`library_scan.c`](patch/library_scan.c) · [`library_query.c`](patch/library_query.c) | [Scan](test/fw/test_library_scan.py) · [Library end to end](test/fw/test_e2e_library.py) |
| Cover Flow | [`coverflow.c`](patch/coverflow.c) · [Rendering](docs/internals.md#coverflow-depth) | [Browsing](test/fw/test_coverflow.py) · [Renderer](test/coverflow.py) |
| Queue or Now Playing | [`playback.c`](patch/playback.c) · [`now_playing.c`](patch/now_playing.c) | [Playback](test/fw/test_playback.py) · [Now Playing](test/fw/test_nav_playing.py) |
| EQ | [`peq_ui.c`](patch/peq_ui.c) · [`peq_player.c`](patch/peq_player.c) | [EQ page](test/fw/test_peq_page.py) · [Audio filters](test/peq.py) |
| App discovery or installation | [`addon.c`](patch/addon.c) · [`netupdate.c`](patch/netupdate.c) | [App host](test/fw/test_addon.py) · [App page](test/fw/test_addon_page.py) · [Installer](test/fw/test_netupdate.py) |
| Build or stock layout | [`build.py`](tools/build.py) · [`offsets.inc`](patch/offsets.inc) | [Builder](test/unit/test_build.py) · [MIPS payload](test/patch.py) |

### Where new code goes

`patch/navigation.c` is the UI's core: the hooks, input and the shared paint helpers. Its sections are listed at its top, each under a banner of asterisks. Don't add a feature to it. Give the feature its own file in `patch/`, list it in `NAVIGATION` in [`tools/build.py`](tools/build.py), and declare what other files use in `patch/navigation.h` under its file's name, as `smart_wifi.c` and `system.c` do. Change navigation.c only where the code you change lives there, and say why in the pull request if you add to it.

Per-script display code (which face draws which characters, a script's line-break or capital rule) goes in `patch/script.c` (a per-character rule as `static inline` under its heading in `patch/peq.h`), and the fonts' ranges and letters in its half of `tools/build.py`: see Scripts under [Themes](docs/internals.md#themes).

A helper another file calls for every row or pixel goes in `navigation.h` as `static inline`. Mark one `__attribute__((pure))` only if it writes nothing, not even a lazy first load (`accent()` reads the settings on its first call), always returns, and reads no `volatile` memory or state another thread writes: clang may keep one call for several, across a change it can't see. Called across files without that, it runs slower, and the paints can outgrow `test/patch.py`'s instruction limit.

## License

Contributions are under the [GNU GPL v3](LICENSE) (GPL-3.0-only), the project's licence. By opening a pull request you license your change under the same terms as the file it changes.
