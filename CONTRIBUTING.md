# Contributing

Thanks for helping. Bug reports, fixes and new apps are all welcome.

## Reporting a bug

Open an issue with:

- the **CFW. Version** row from **System settings → About**
- what you did, what you expected and what happened
- the output in use (wired, Bluetooth with the codec, or USB), for sound problems
- `q2-crash.log` from the card's root, if there is one, and `q2-crash.log.1` and `.2` beside it (the two before it)

Ideas go in a feature request issue or on Discord. Security problems go through [SECURITY.md](SECURITY.md), not an issue.

## Adding an app

Apps live in their own repos, not in the firmware. The quickest start is to point Claude, or the assistant you use, at the app closest to yours and at [internals.md's Card apps](docs/internals.md#card-apps), and ask for a new app made the same way:

- **Menus Q2 Pod draws** (lists, search, actions, settings rows, in the user's theme): [Mixtape](https://github.com/DiamondBond/q2-mixtape) in C; [Deck](https://github.com/DiamondBond/q2-deck) and [EQ Studio](https://github.com/DiamondBond/q2-eq-studio) in Go, which add a phone page through a QR code.
- **Logging in to an online service:** [Plex](https://github.com/lampsonlnguyen/q2-plex), and [Vault](https://github.com/js-surya/q2-vault) to keep the login sealed on the card.
- **The whole screen:** [Videos](https://github.com/DiamondBond/q2-videos) keeps Q2 Pod's menus and plays on the framebuffer; [Buddy](https://github.com/DiamondBond/q2-fidget) and [Groovebox](https://github.com/DiamondBond/q2-groovebox) draw everything themselves; [Emu Hub](https://github.com/lampsonlnguyen/q2-emuhub) runs emulators. The games in [`sources.list`](sources.list) work this way too.

To list one on the App Store page, open a pull request adding a line to [`sources.list`](sources.list): `owner/repo Name`. A game goes under `[Games]`, any other app above it. The repo needs a release with a zip; see [internals.md](docs/internals.md#q2-shelf).

## Changing the firmware

1. Build and test as in [building.md](docs/building.md). `python3 -m pytest test/unit` and the [type check](docs/building.md#type-check) run on every pull request; run the scripts in `test/` that cover what you changed too. `tools/check.sh` runs what CI does that needs no stock ZIP; `tools/check.sh --full` adds a `--dev` build and every suite that reads one, in `dist/dev-<hash>`: a folder per state of the build's sources, reused while they're unchanged whatever the commit, which you delete by hand.
2. Try it on a Q2 if you can. A `--dev` build installs over any other and starts [`q2remote`](docs/remote.md) for screenshots and input over Wi-Fi. Without a Q2, [Q2 Emulator](https://github.com/bryanmario/q2-emulator) boots the firmware itself under QEMU (Windows for now), so the build's own screens, lists and navigation run from an `update.tar` and a card folder, with touch, the wheel and the buttons. It has no sound, a track doesn't play on, Bluetooth finds nothing, and its speed isn't a Q2's.
3. Run `./tools/format.sh`. It formats every tracked C file and, with prettier, the Markdown docs; CI fails a pull request whose C it would change (`tools/format.sh --check`), with clang-format 23 (`pip install clang-format==23.1.5`).
4. Add a line for anything a user would notice under the top version in [changelog.md](docs/changelog.md), in plain words: what changed, not how. Don't change `VERSION`.
5. Explain how a fix works, and anything it doesn't cover, in [internals.md](docs/internals.md) and the code.

A comment or doc line starting `ponytail:` marks a deliberate shortcut: it names the limit (a case left out, a cost, a guess about stock) and what would lift it, such as `ponytail: the touch is polled per tick, so a tap shorter than a tick is missed; ending it on the pointer's own down event would catch every one`. Write one wherever you leave such a limit, so it can be found again.

Commit titles are `area: what changed`, such as `audio: a skip on Bluetooth no longer crackles`. Keep one change per pull request.

### Where new code goes

`patch/navigation.c` is the UI's core: the hooks, input, the shared paint helpers and Now Playing. Its sections are listed at its top, each under a banner of asterisks. Don't add a feature to it. Give the feature its own file in `patch/`, list it in `NAVIGATION` in [`tools/build.py`](tools/build.py), and declare what other files use in `patch/navigation.h` under its file's name, as `smart_wifi.c` and `system.c` do. Change navigation.c only where the code you change lives there, and say why in the pull request if you add to it.

Per-script display code (which face draws which characters, a script's line-break or capital rule) goes in `patch/script.c` (a per-character rule as `static inline` under its heading in `patch/peq.h`), and the fonts' ranges and letters in its half of `tools/build.py`: see Scripts under [Themes](docs/internals.md#themes).

A helper another file calls for every row or pixel goes in `navigation.h` as `static inline`. Mark one `__attribute__((pure))` only if it writes nothing, not even a lazy first load (`accent()` reads the settings on its first call), always returns, and reads no `volatile` memory or state another thread writes: clang may keep one call for several, across a change it can't see. Called across files without that, it runs slower, and the paints can outgrow `test/patch.py`'s instruction limit.

## License

Contributions are under the [GNU GPL v3](LICENSE) (GPL-3.0-only), the project's licence. By opening a pull request you license your change under the same terms as the file it changes.
