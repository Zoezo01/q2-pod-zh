# Building

| Path      | Holds                                                                        |
| --------- | ---------------------------------------------------------------------------- |
| `patch/`  | The firmware payload (C, MIPS assembly, linker script) and the iPod UI audit |
| `tools/`  | Build, port and release scripts                                              |
| `test/`   | Python tool tests, host firmware tests and MIPS emulator suites               |
| `assets/` | Boot splash, added icons (`icons/`) and the README banner                    |
| `docs/`   | Documentation                                                                |

## Choose a check

Run commands from the repository root. Start with the [test closest to your change](../CONTRIBUTING.md#find-the-code-and-tests).

### Existing Windows checkouts

Run `git ls-files --eol -- assets/web/q2cgi patch/usb_charge.sh`. If either script shows `w/crlf`, save any local edits first. Check that `git status --short -- assets/web/q2cgi patch/usb_charge.sh` prints nothing. Move both scripts outside the checkout as a backup, then run these commands from the repository root. Both scripts should now show `w/lf`.

```sh
git restore --worktree -- assets/web/q2cgi patch/usb_charge.sh
git ls-files --eol -- assets/web/q2cgi patch/usb_charge.sh
```

### Without a Q2 or stock ZIP

In a Python virtual environment, install the dependencies and run the Python tool tests.

```sh
python3 -m pip install -r requirements.txt -r test/unit/requirements.txt
python3 -m pytest test/unit
```

For firmware C, use a host C compiler and [position-independent Python](#firmware-tests). For example, to check just the library scanner, run

```sh
python3 -m pytest test/fw/test_library_scan.py
```

[`tools/check.sh`](../tools/check.sh) runs both suites, type and coverage checks, clang-tidy and formatting. It also needs [mypy](#type-check), [clang-tidy](#clang-tidy) and [clang-format](../CONTRIBUTING.md#changing-the-firmware). The [test catalogue](#tests) lists the standalone scripts and their extra dependencies.

### With the stock ZIP

After installing the [build requirements](#requirements), run

```sh
tools/check.sh --full 'Q2 Firmware V1.39.zip'
```

For a lighter load on your PC, run `Q2_JOBS=1 tools/check.sh --full`. This runs the release suites one at a time and limits the host C build, the firmware compile, clang-tidy and third-party builds to one job each. The sanitised run shares one firmware build and starts a pytest process for every four test files, two at a time or one with `Q2_JOBS=1`, to release memory between them. An explicit `Q2_THIRDPARTY_JOBS` still takes precedence for third-party builds.

The full check adds a development build, the MIPS tests, the host suites and a sanitised firmware run. It reuses `dist/dev-<hash>` while the build inputs match. Remove that directory to force a rebuild after a toolchain change. The next full check removes builds no check has used for a day.

Run this after changing `sources.list`, a painter, a row label or `patch/offsets.inc`. CI lacks the stock ZIP for [`test/patch.py`](../test/patch.py). If you can't run the full check, say so in the pull request. For a change that should leave Classic unchanged, [compare draw traces](#compare-draw-traces).

### With a Q2

Try the affected controls, themes and audio outputs on the player. A [development build](#build) supports [screenshots and remote input](remote.md). Record the firmware version and the steps you tried in the pull request. Host tests can't tell you how fast a screen feels or how a transition sounds.

## Requirements

- clang, lld and llvm-objcopy
- squashfs-tools 4.6 or later (tested with 4.6.1 and 4.7.5)
- ImageMagick 6 or 7 for the iPod UI's settings icons (`convert` or `magick`; tested with 6.9.12)
- The test dependencies: `pip install -r requirements.txt`
- For the rebuilt third-party components ([third-party.md](third-party.md)): the network on the first build, which builds a MIPS toolchain and the pinned sources into `~/.cache/q2-thirdparty` (about a quarter of an hour with 16 jobs, once, and some 6 GB of disk meanwhile; it needs a C and C++ compiler, make, autoconf, automake, libtool, m4, bison, flex, texinfo, gawk, patch, perl, python3, cmake, pkg-config, the curses headers, and bzip2, xz, unzip, file and which); bwrap, qemu-mipsel, ffmpeg, `/dev/fuse` and a `/etc/subuid` range for `test/thirdparty.py`
- [Q2 Firmware V1.39.zip](https://drive.google.com/file/d/1RkrLMuJQR3_6w4qNDK8skdnY4yVoc1zP/view?usp=drive_link) from Shanling. Keep the ZIP intact. The build checks it against the SHA-256 hash below.

```text
e70d0d16e2bfc843f563287d3554c0f746eba31f4a74751b1353b80447ff656d
```

## Build

```sh
python3 tools/build.py 'Q2 Firmware V1.39.zip' --out /tmp/q2-build                 # release build
python3 tools/build.py 'Q2 Firmware V1.39.zip' --out /tmp/q2-dev --dev             # test build
```

Rebuilt firmware uses `assets/boot-logo.jpg` as the boot splash. Pass another 320x375 JPEG with `--logo` to use your own; see [boot.md](boot.md#custom-boot-logo).

The build replaces the stock equalizer page with a 30-band PEQ editor (bands, shelves, preamp, on/off, presets, stock's built-in genre presets, `/EQ` import) and patch `hciplayer`'s equalizer filter with the matching DSP. Both also clear the 44.1 kHz AAC capability bit in `bluealsa` (see [internals.md](internals.md#bluetooth-aac)).

Q2 Pod's own Last.fm API pair, which Link Last.fm and the uploads use on a card without one, comes from a file outside the repo: `~/.config/q2-pod/lastfm.ini`, or the file `Q2_LASTFM` names, with `API_KEY=` and `API_SECRET=` lines. A build without it has no pair of its own, so its Link Last.fm needs the card's; the manifest's `lastfm_app` says which, and `tools/release.py` refuses a release without one ([internals.md](internals.md#scrobbling)).

### FLAC fast paths

On by default: all three (sync, LPC and output, `flac_words` in `tools/peq.py`). `--stock-flac` builds the stock decoder paths instead. Each is checked against the pinned V1.39 player.

### Versioning

The updater refuses only a firmware whose version literal is identical to the installed one (`update_firmware`, `0x5065f4`; the online check `check_otginfo`, `0x506b1c`). So each build carries a 5-character tag, `VERSION` (`x.y.z`, single digits) and `BETA` (a pre-release's beta number, 0 for the release) packed as `V<xyz><beta>`; a release build stops unless both are single digits. For example, 1.8.0 beta 2 is `V1802` and 1.8.0 is `V1800`, so each beta and then the release installs over the one before. Releases up to 1.8.0 BETA were packed as `V<xyz>I` (1.0.0 was `V100I`). The mod installs over stock and over any other build, and stock V1.39 installs back over it.

About's **FW. Version** row reads the same literal, so it shows the stock firmware's version (`STOCK_VERSION`, from the stock `firmware_v20.info`). A **CFW. Version** row below it shows `<version>`, plus ` beta N` in a beta, or ` dev N` in `--dev` builds. Release tags use the plain version (`1.0.0`); releases up to 1.0 were `V`-prefixed. Each release carries `update.tar`.

`--dev` takes the higher of the local `.build-number` and the `build-number` in the Git directory shared by all worktrees, then adds one. It holds an exclusive lock on `build-number.lock` in that directory from the first read until both counters have been replaced, shared counter first. Parallel builds therefore reserve different numbers. A failure to locate the Git directory or an I/O error reading a counter stops the build. A missing or malformed counter counts as zero. A source archive uses only `.build-number` and `.build-number.lock`. Separate clones count independently.

The tag is `V` plus the number in three base-36 digits, then `i` (`V001i`, `V002i` … `VZZZi`, then `V001i` again). The updater installs each test build over the last and the release over any of them. The release procedure never passes `--dev`. The manifest records the build number as `dev` (`false` otherwise).

`--update-repo OWNER/NAME` points **Network update** at another GitHub repo's latest release, so a fork's test builds update from the fork's own releases. It defaults to `DiamondBond/q2-pod`, so a build without it is unchanged. The manifest records it as `update_repo`, and `tools/release.py` refuses a build that points anywhere else.

Development builds also start `q2remote`, a key-gated root shell with screenshots and input over Wi-Fi, for developers and agents; see [remote.md](remote.md).

## Tests

The C programs that the host suites build live in `test/host_c/` as `.inc` files, not `.c`, so [`tools/format.sh`](../tools/format.sh) leaves their text alone. `test/peq.py`'s are `peq_*.inc`; `test/coverflow.py` joins its `coverflow_*.inc` parts, in order, into one C file, so the parts' statics see each other.

```sh
python3 test/peq.py                        # PEQ parser, storage, DSP, EQ page (both tabs), 3EQ filters, player, visualizer FFT and scrobble upload (host cc; player needs -m32 libs, upload libcrypto, surround recording ffmpeg)
python3 test/peq.py --captures /tmp/eq --font BUILD/default.ttf  # the same, plus the EQ page's Simple tab in both iPod themes as PNGs
python3 test/coverflow_position.py          # position pixels, wheel/touch redraw and fade (host cc)
python3 test/coverflow.py                  # Coverflow art cache and depth renderer (host cc -m32, pthreads)
python3 test/coverflow.py --captures /tmp/cf  # the same, plus the renderer's frames as PNGs
python3 test/mp3.py                        # native Xing seek bounds, CRC and truncated headers; TXXX encodings
python3 test/mp3_gapless.py                # gapless parser/PCM and generated LAME/FFmpeg comparisons (cc, lame, ffmpeg, pkg-config, libavcodec/libavutil/libmad development files)
python3 test/mp3_gapless_player.py BUILD   # the built gapless hooks, then stock's demuxer and libmad under Unicorn on generated files (lame, unsquashfs, readelf)
python3 test/build.py                      # the boot logo's size, dev tags, and the boot scripts (S90play's dual boot and crash log, S11logo's splash) under the host sh; no ZIP or emulator
python3 test/build.py 'Q2 Firmware V1.39.zip'   # packaging checks (custom logo, quoted paths, a file gone while packing)
python3 test/build.py --build BUILD         # a finished build's payloads, separate wheel and screen releases in tslib, and packaging
python3 test/remote.py                     # q2remote's host shell, auth, shots and --prof
python3 test/thirdparty.py BUILD           # the rebuilt OpenSSL, curl, zlib, SQLite, libpng, libjpeg-turbo, ntfs-3g, BusyBox, wpa_supplicant and FFmpeg in a bwrap chroot of BUILD's rootfs under qemu-mipsel: versions, links, BusyBox and libjpeg against stock's, an NTFS mount, TLS (network; --offline skips it) (third-party.md)
bash test/wifi_transfer_cgi.sh             # Wi-Fi transfer's file manager (assets/web/q2cgi) under the host's busybox ash (the Q2's is 1.38.0 with stock 1.31.1's applets, [third-party.md](third-party.md#busybox)): no ZIP or build; on a tmpfs at /mnt/mmc (one already there, or its own as root); --fat for a FAT32 image and its short-name cases (root). GitHub runs both on every pull request
python3 test/playback.py /tmp/q2-build     # grouped traversal, snapshots and the wheel's ticks (cc)
python3 test/patch.py /tmp/q2-build        # the patched MIPS payload, wheel and UI scenarios (cc)
python3 test/patch.py /tmp/q2-build coverflow nav_lists  # only those files of test/scenarios/
python3 test/chapters.py                   # embedded chapter parsing, both MP4 formats and async extraction
python3 test/m4b.py /tmp/q2-build          # native TagLib M4B/MP4 metadata dispatch
python3 test/id3.py /tmp/q2-build          # the built player's MP3 ReplayGain on ID3v2.3/2.4 tags
python3 test/taglib_id3.py /tmp/q2-build   # the built libtag's ID3v2 reading (frames past an empty frame or a v2.2 picture) under Unicorn; --stock runs the unpatched one, which fails
python3 test/dlna_library.py /tmp/q2-build # the built libdmr's reading of requests, metadata and QPlay track lists under Unicorn; --stock runs the unpatched one, which fails
python3 test/hci_wait.py /tmp/q2-build     # the built player's futex waits for Play and while paused
python3 test/hci_http.py /tmp/q2-build     # songs from a stand-in web server, and its impossible replies
python3 test/hci_ao.py /tmp/q2-build       # the real player against an emulated PCM, including gapless changes, idle close and restart, DSD64/128 over DoP and DSD256/512 as PCM
python3 test/bt_resample.py /tmp/q2-build  # the built player's Bluetooth resampler across a gapless change
python3 test/xfade_player.py /tmp/q2-build  # the built player's crossfade: the hold, the mix at the same and another rate, the drops
python3 test/hci_natural.py /tmp/q2-build   # natural changes in the real player: a bit-exact seam, a bad next file, an understated length, a late preload, Crossfade's late next and moved fade
python3 test/player_seam.py /tmp/q2-build   # AAC, Opus and Vorbis gapless trims in the real player, each format's seam and each wrong tag against stock (ffmpeg, unsquashfs)
python3 test/mp3_gapless_player.py /tmp/q2-build  # built MIPS gapless hooks, preload isolation, seeks and cleanup
python3 test/ldac.py /tmp/q2-build         # shipped LDAC intermediate rates and native adaptive controller
python3 test/headset_io.py /tmp/q2-build   # real MIPS headset worker with simulated kernel I/O (cc)
python3 test/bluealsa.py /tmp/q2-build     # the patched bluealsa's DROP paths against stock's, delayed encoder signal
python3 test/alsa.py BUILD QEMU_MIPSEL     # ALSA startup lock regression (see internals.md)
python3 test/ui_preview.py BEFORE AFTER OUT_DIR  # not a test: side-by-side iPod layout review sheets of two builds (or one build's two themes; --themes, ImageMagick)
python3 -m pytest test/unit                # tools/: no stock ZIP, no build, no Q2 (pip install -r test/unit/requirements.txt); GitHub runs it on every pull request
python3 -m pytest test/fw --basetemp ~/.cache/q2-pytest/fw  # the firmware's C on this machine: no stock ZIP, no build, no Q2 (see Firmware tests)
```

- **MIPS suite:** `test/patch.py` executes the actual patched payload and the stock key and touch filters under Unicorn. UI services are mocked; the one other mocked boundary is Key Tone's click of the speaker: its write to `/dev/mcu`, and the `system()` call stock makes when that fails. Case coverage lives in `test/scenarios/`, a file per area. `test/patch.py` lists them and runs each in a process of its own, `Q2_JOBS` (4) at a time, about 100 seconds in all, or only the files you name. It prints every file's output in the list's order and names each that failed. The emulator is `test/q2emu.py`: `Machine`, the mocks, and the machines, helpers and constants scenarios share, imported by name. A scenario file reads nothing another one sets: a helper two of them need goes in `q2emu.py`, and takes its machine as an argument. Add a new file to `SCENARIOS` in `test/patch.py`. `classic_modern` runs `flat_pages` as it imports its helpers, so only `classic_modern` is listed. Run the payload, headset worker, metadata dispatch and packaging checks for both Stock and iPod builds.
- **Where a machine's hook runs:** `Machine.hook` (the mocks, and what a test's subclass adds) is Python, so Unicorn does not call it at every instruction: a small C filter, compiled as the suite starts (`cc`), calls it at each symbol's address, at each address a mock is set at and anywhere in the mocks' own region (`0x1000000` up). A hook that tests any other address itself (a place inside a stock function) names it first with `watch(address)`, or is never called there. `test/playback.py` and `test/headset_io.py` import the same machine from `test/q2emu.py`.
### Compare draw traces

Capture the baseline with its own sources checked out. Repeat after the change with the new build. Each run checks that its build matches the sources.

```sh
Q2_TRACE=/tmp/before.trace python3 test/patch.py /tmp/q2-before
Q2_TRACE=/tmp/after.trace python3 test/patch.py /tmp/q2-after
python3 test/tracecmp.py /tmp/before.trace /tmp/after.trace
```

- **Draw-call trace:** `Q2_TRACE=FILE python3 test/patch.py BUILD` also writes every draw and widget-property call, each hook's return and each passed case to FILE, by value: payload addresses appear as symbol names (or `P`), stack ones as `S`. Two builds that draw the same give the same file but for the few values below, so it checks a refactor that should change nothing on screen. With `Q2_CARD_THEME=FILE` too, every Classic and Classic Modern machine reads FILE as its card theme, which those themes take none of: the trace should match the run without it, and the run prints how many reads it served.
- **Proving a move between files:** `python3 test/tracecmp.py BASE.trace NEW.trace` compares two traces with the values that aren't address-free or build-free masked (a `_ringnav_box` key's string address, `t9_box`'s leftover `$v0`, a `--dev` build's tag and number), matches the cases by their `== N` lines and prints each line that differs under its case, then `identical, N cases` or the counts. `--split OLD=NEW`, repeatable, allows a `ret` line of the same length whose hook name or `$v0` is OLD in the base and NEW in the new trace, every other field equal: a destroy handler renamed by a move (`--split page_closed=qm_closed`) or a void function's leftover `$v0` naming another file's struct (`--split st=qm`). Allowed lines are still printed, and each pair used is counted. `python3 test/callcmp.py BASE_BUILD BUILD` lists each function whose count of calls to a payload function changed, as when a helper stops being inlined. Both exit 1 on a difference. `python3 test/budget.py BUILD CASE` runs `test/patch.py` up to the trace's `== CASE` line and prints each call of that case, by file and line, against its limit (`Machine.budget`) as `test/patch.py` counts it (from the last nested run's start, as Unicorn's count restarts there), then the largest call's instructions by function; on an instruction limit, CASE is one past the last `== N` the run wrote.
### What the build and emulator check

- The builder keeps the verified stock ZIP in memory and streams its root filesystem to disk. Release packaging compares the two builds a MiB at a time and copies those same bytes into a temporary file. Only a complete match gets the release filename.
- **Known gap:** the stock rounded vgcanvas branch can't run end to end under Unicorn 2.1.4. Stock is built `-mfp64`, and Unicorn's MIPS32 FPU only implements `FR=0`, so its 64-bit conversions trap. The test runs the branch up to that instruction and asserts the calls before it.
- **Reproducibility:** the build writes the archive in a temporary directory under the output directory and renames it to `update.tar` after closing it and computing its SHA-256. Two fresh builds must produce identical `update.tar` files. Packaging verifies MD5 entries, unchanged kernel and rootfs metadata, and a rootfs no larger than stock.
- **Space:** the payload is built with `-Oz`, and every stock executable and shared library ships its `.pdr` section (MIPS procedure descriptors, outside every segment, never read at run time) zeroed: demo's 438,656 bytes, and 3.3 MB in 192 others (`zero_pdr`), whose zeroing saves about 530 KB. Kernel modules keep theirs. mksquashfs packs file tails into fragments (`-tailends`), which saves about 26 KB.
- **Free space:** the repacked `rootfs.squashfs` may be no larger than stock's, 50,688,000 bytes, the size the stock update proves fits, and must leave `ROOTFS_FREE_MIN` (`tools/build.py`) of it unused. mksquashfs pads to 4,096 bytes, so free space moves in such steps. A build under the floor stops before `update.tar` is written, with `Repacked rootfs leaves … bytes of stock size free` and how many it is short. `unsquashfs -ll` of its `rootfs.squashfs` beside the last release build's shows what grew: shrink that, or lower `ROOTFS_FREE_MIN` in the same change. A custom logo counts too: see [Boot](boot.md#making-a-logo-that-works). The build summary, `manifest.json` and the packaged `release.json` record the same three margins in bytes. `payload_room` measures the gap from the payload’s end to `SCRATCH`. `state_room` measures the gap from the end of its state to `SCRATCH + SCRATCH_MAX`. `rootfs_room` counts space left after the required reserve.
- **Stock files** are read by offset from a memory map of `root.pseudo`, the working copy made by `unsquashfs -pf`. The builder edits the inode list separately. After hashing the originals it zeroes the audited `.pdr` sections in place and shifts the file data to fit the new list. Repack verification keeps the inode list in memory and reads the file data in chunks. It doesn't compare sizes, so mksquashfs runs with `-exit-on-error`: a file it can't read stops the build instead of being packed empty.
- **Manifest checks:** the runner refuses a `manifest.json` whose `source_sha256` doesn't match the current patch sources, and verifies the stock, patched and payload hashes against it.
- **Guards:** the builder rejects any `patch/contexts.inc` name that isn't a window name in the stock rootfs UI assets, so an allowlist typo can't silently disable a screen. Widget offsets and shared ABI constants live in `patch/offsets.inc`, which both the payload and the test mocks read.
- **Limits:** instruction counts are mocked-service measurements, not hardware latency.

## Firmware tests

`test/patch.py` runs the real MIPS payload, but it needs a build, so a stock ZIP. `test/fw` runs the firmware's C without one, on every pull request and push to `main` (`.github/workflows/firmware.yml`, with the host suites above that need no build).

`test/fw/host.py` compiles `navigation.c` and `tools/peq.py`'s `UI_SOURCES`, the payload's own files, as they are for the Q2, not through `PEQ_HOST`, and links them into one library the tests load with ctypes. Their `stock.h` is `tools/build.py`'s own (`stock_header`) and `themes.inc` `tools/theme.py`'s, and `peq_platform.h` lays stock's functions out as `tools/peq.py` does, so the colour path through `peq.h` is the device's. A stock call, or a libc call with effects outside the process, is a stub: it records the call and returns 0 of its declared type (a float in the float register), or what the test's `fw.mock` returns; `tk_snprintf` and `tk_strcmp` answer as `vsnprintf` and `strcmp` unless mocked, and `__errno_location` answers the address of the library's own `fw_errno`, 0 at each load. So a test can't touch the card, the network or this machine.

```sh
python3 -m pytest test/fw --basetemp ~/.cache/q2-pytest/fw
python3 -m pytest test/fw -n logical --dist loadfile --max-worker-restart 0  # the same on every CPU, as GitHub runs it (pip install pytest-xdist==3.8.0)
Q2_FW_SANITIZE=1 ASAN_OPTIONS=detect_leaks=0:allocator_may_return_null=1 LD_PRELOAD=$(cc -print-file-name=libasan.so) \
    python3 -m pytest test/fw/test_lyrics.py --basetemp ~/.cache/q2-pytest/fw-asan  # AddressSanitizer and UBSan, a few files at a time: the whole suite in one process needs about 14 GB (tools/check.sh --full splits it)
Q2_FW_STRICT=1 python3 -m pytest test/fw    # fail a test that reaches a stub tools/ doesn't declare, unmocked
Q2_FW_PSEUDO=1 python3 -m pytest test/fw    # every text tr() knows three times its bytes; with Q2_FW_SANITIZE, what a long translation overflows
```

- **Where it writes:** each test opens the built library and closes it afterwards. Only overlapping loads need private copies. A passing test's directory goes (`tmp_path_retention_policy`); a run leaves the session's build, a few MB. pytest's default base is under `/tmp`, which is RAM on many systems, so `--basetemp` on disk is the safer habit. A test that crashes the C (a segfault, a divide by zero) ends the whole run: `-v` names it.
- **On every CPU:** with [pytest-xdist](https://pytest-xdist.readthedocs.io), `-n logical` starts a worker for each CPU, `--dist loadfile` gives each test file to one worker, in the file's own order, and `--max-worker-restart 0` ends the run at a test that crashes the C, with the test named in the summary. The workers share one build of the library, which the first to need it makes (`conftest.py`'s `library`), and gcovr finds the same lines and branches as one process leaves. `firmware.yml`'s plain `test/fw` run goes this way; its sanitised one starts a process for every four files, which gives ASan's memory back.
- **Python:** stock's fixed addresses (0x400000-0xc00000) must be free, so the python has to be position-independent. Debian's and Ubuntu's own `/usr/bin/python3` isn't; one built with the toolchain's default `-pie` (Arch's, Fedora's, `actions/setup-python`'s builds) is. conftest stops with a message on one that isn't.
- **Mirrors:** `fw.var` checks a ctypes Structure mirror against the symbol's size, so a C struct that changed fails there instead of reading wrong offsets; `host.offsets(obj, type)` reads a struct's offsets from the debug info where a mirror would be fragile.
- **q2video:** `test/fw/video_host.py` needs an x86-64 host to read the child process arguments from the stack. It builds `patch/video.c` into a separate library with stubs for glibc and alsa-lib. `fw_video_run` runs `main` to its return and `test/fw/test_video.py` answers the stubs as a simulated Q2.

- **Writing one:** `fw.fn('lyrics__lrc_time', restype, *argtypes)` reaches a static as `<file>__<name>`, and `fw.mock` and `fw.calls` take stub names: a stock function's, or `fw_<name>` for libc (`fw_fopen`). Work out the expected answer from what the function is for before running it.
- **Song durations:** `python3 -m pytest test/fw/test_durations.py test/fw/test_nav_library_pages.py -k 'durations or long_songs or lengths or cue'` covers the shared cache, Long Songs and Update Library's pass; Classic's turned panel and the MIPS worker are `test/patch.py`'s.
- **A known bug** stays as `@pytest.mark.xfail(strict=True, reason='BUG: ...')`: the test fails the job as soon as the bug is fixed, until the mark goes.
- **Limits:** the code runs 64-bit, so `long` and pointers are wider than on the Q2, and stock widgets' layouts don't hold. Code that depends on those stays with `test/patch.py`. `peq_player.c`, `mp3_gapless.c` and the FLAC paths are the player's, tested by `test/peq.py` and `test/mp3_gapless.py`.

## Type check

`.github/workflows/tests.yml` runs [mypy](https://mypy-lang.org) over `tools/`, `test/unit` and `test/fw` on every pull request and push to `main`. Few functions carry annotations, so mypy checks the bodies of unannotated ones too (`check_untyped_defs` in `pyproject.toml`): a misspelt name, a wrong argument count, a `None` used as a value, bytes for a str.

```sh
pip install -r requirements.txt -r test/unit/requirements.txt mypy==2.4.1
mypy tools test/unit
mypy test/fw  # its own run: test/unit has a conftest module too
```

- **`need(value, message)`** in `tools/build.py` is `check` for a search or lookup that can come back `None`: it returns the value or raises the same `ValueError`. mypy can't see through `check(m is not None, ...)`, and `re.search(...)[1]` alone fails.
- **Off on purpose:** `func-returns-value` (the tests' mocks return `list.append`'s `None`) and `var-annotated` (an empty list or dict). A name may take a new type (`allow_redefinition_new`), as in `d = pathlib.Path(d)`.
- **ctypes `_fields_`** is one list, `[*((k, C.c_int) for k in ...), ('x', C.c_void_p)]`: mypy reads lists added together as a list of `object`, which `Structure` refuses.

## clang-tidy

`tools/tidy.sh` runs [clang-tidy](https://clang.llvm.org/extra/clang-tidy/) 23 with the root `.clang-tidy` over the C that `test/fw` builds (`NAVIGATION` and `UI_SOURCES`), with the Q2's flags, against the headers `test/fw/host.py` writes, so it needs no stock ZIP. Then `clang -fsyntax-only` with the same flags and `-Werror` fails on any warning the firmware build would: that pass is also what holds [stock's types](internals.md#stock-handles) on a pull request, an event passed as a widget among them, since `test/fw`'s own build turns that warning off. `firmware.yml` and `tools/check.sh` run it; it fails on any hit. Name files to check only those.

```sh
pip install clang-tidy==23.1.4  # or your distribution's clang-tidy 23
tools/tidy.sh
tools/tidy.sh patch/navigation.c
```

- **Checks:** `bugprone-*` and the clang static analyzer, less what the codebase does on purpose (listed in `.clang-tidy`), and caps on a function's lines and cognitive complexity just above today's largest, so none grows past them.
- **A hit the analyzer can't see past** (a caller's bound, a table sized by its count) gets `/* NOLINTNEXTLINE(check): the invariant */` above it, naming why it can't happen. A hit that can happen gets a fix.

## Mutation tests

`.github/workflows/tests.yml` runs `test/unit` on every pull request and push to `main`. `.github/workflows/mutation.yml` runs [mutmut](https://github.com/boxed/mutmut) on every function in `tools/`, and on Sundays `test/cmut` over the C ([below](#c)). mutmut breaks a copy of each function in one small way at a time and checks that `test/unit` notices. It uploads every surviving mutant and mutmut's log as `surviving-mutants`.

- **Pull requests:** mutate only the functions they add or change since their base commit (`targets.py --since`), and report the score in the run's summary without failing. `targets.py` asks mutmut's own generator which functions have mutants, so a change to a decorated function (but for a lone `@staticmethod` or `@classmethod`) or to one with nothing to mutate, such as `return self.x`, mutates nothing.
- **Nightly:** mutmut keeps a hash of each function with its results in `mutants/`, which the workflow caches, and reruns only the mutants of functions whose code changed. It finds each function's tests afresh, so a function added since Sunday gets its tests, and copies `patch/`, `assets/`, `docs/` and `test/` again. A function already marked as reached by no test keeps that until Sunday. A night with no change to `tools/` still makes every mutant and finds the tests, about three minutes on a desktop. A change to `test/unit`, `test/release.py`, `test/mips.py`, the requirements, or a `.S` file in `tools/` starts the cache afresh: mutmut keeps its old copies of those, and tests read them. The job fails under 90%, a floor under a fresh run's score: it catches a collapse, not each survivor.
- **Sundays, and by hand from the Actions tab:** everything from scratch, because a cached result can't see a change outside its own function, such as a module's constant or a function it calls. art.py's mutants are the slowest, because drawing the images is slow; everything else's are quick. GitHub's runners are slower than a desktop: one tested 16,519 of 20,043 mutants in 4 hours, before art.py drew faster, so the job allows 330 minutes. mutmut gives a mutant only the tests that called its function during its stats pass, so there each `test_art.py` test starts with art's caches cleared and draws what it reads: every art.py mutant runs every test that reads its images. A mutant's own run draws once a session: only the two tests that read the pane's icons draw those, the slow part, and the rest share one drawing. One of them checks the other tests' images are the shipped theme's. mutmut forks each mutant's run from a process that has already run the tests, so `conftest.py` clears every `functools` cache at the start of a session, or art's cached images would hide the mutants under them, and caps each process at 4 GB, as a mutant can loop for ever filling memory.

```sh
pip install -r requirements.txt -r test/unit/requirements.txt
mutmut run                                                  # all of tools/; needs clang, lld and llvm
mutmut run $(python3 test/unit/targets.py --since main)     # or only what a branch changes
python3 test/unit/report.py --survivors /tmp/survivors.txt  # score, table, each survivor's diff (--since as above)
```

- **Needs no stock firmware:** the fixtures in `test/unit` are synthetic, and the stock ZIP is neither fetched nor kept. A function that pins a Shanling file's hash or links against one carries `# pragma: no mutate block` on its `def` line, so it has no mutants: `compile_payload`, `patch_asset`, `compile_common` and `patch_player`. They stay with the scripts above, which need a build. A new one gets the same pragma.
- **Keep tests behind the fence:** a mutant changes a command before it runs, and `q2remote`'s commands are shell scripts for a live Q2. `test/unit/conftest.py` refuses every process but the compilers, along with sockets and signals, and hides `Q2_HOST`. `test/remote.py` runs real commands through a real shell, so it stays out of `test/unit`.
- **`build()` and `patch_demo()`** carry `# pragma: no mutate block`. mutmut writes out a whole copy of a function per mutant, so one this long never finishes generating (440 lines made a 96 MB file). The pragma is on art.py's `wave()` too: only `WAVES` calls it, at import, before mutmut can switch a mutant on, so all 21 of its mutants survived.
- **Survivors are not all gaps.** Most left are equivalent (`<I` as `<i` on a word under 2^31).

### C

mutmut mutates Python only. For the C (1,158 functions added or changed since 1.2.0), `test/cmut` works one file at a time. `mutate.py` writes each mutant as a whole copy of the file, one token-sized change each: a comparison's neighbours, `&&` for `||`, a constant one up, one down or 0, a condition held true or false, a statement gone, a return of 0. `run.py` compiles each as its tests build it and tests only those that compile to a new object: one the compiler rejects, or that compiles to the original's or an earlier mutant's object, can't behave differently, and none of those count towards the score. A host suite's own build refusing a mutant counts as the compiler's rejection too, not a catch: `mp3_gapless.py`'s wrapper calls `mp3_trim`, which the file alone leaves unused, so it rejects a few mutants the table's flags let through. A compile or link that fails without the compiler naming a line of the source, or for want of room or memory, is the sandbox's failure: the run stops there, unanswered, and its report says it stopped short. Mutants of C run as real code, so `sandbox.sh` runs them in a container with no network, a read-only root and only a 1 GB tmpfs to write, as the fence above can't reach them.

```sh
docker build -t q2-cmut test/cmut
python3 test/cmut/mutate.py patch/headset.c /tmp/cmut/headset  # each mutant a whole copy, and manifest.jsonl saying where
CMUT_PYTHON=$pythonLocation test/cmut/sandbox.sh patch/headset.c /tmp/cmut/headset /tmp/cmut/headset.jsonl --workers 4  # rerun to resume after a stop
python3 test/cmut/report.py patch/headset.c /tmp/cmut/headset /tmp/cmut/headset.jsonl --survivors /tmp/cmut/headset.txt --copy /tmp/cmut/headset-left  # the score; each survivor as a diff
# after a new test: the survivors alone, into a fresh results file
CMUT_PYTHON=$pythonLocation test/cmut/sandbox.sh patch/headset.c /tmp/cmut/headset-left /tmp/cmut/headset-left.jsonl --workers 4
python3 test/cmut/report.py patch/headset.c /tmp/cmut/headset-left /tmp/cmut/headset-left.jsonl --survivors /tmp/cmut/headset-left.txt
```

- **Wired up:** a table in `sandbox.sh` holds each file, its test and what that test reads. `library_scope.c`, `chapters.c` and `mp3_gapless.c` run through their own scripts, which build the file themselves, with the flags the table repeats. `lockscreen.c`, `headset.c`, `visualizer.c` and `onlinematch.c` run through their own `test/fw/test_<name>.py` alone. Another file `test/fw` builds is one more name in the table's `test/fw` line, and its run takes longer the less of it its tests select: a test file that forks runs all its tests for every mutant, as below, so `navigation.c`'s and `playback.c`'s would.
- **`test/fw`'s files:** `test/fw/host.py` builds the library once. A mutant compiles its one file with `host.py`'s flags, its statics renamed as `host.build` renames them, and links with the other objects into a library of its own, which `conftest.py` loads instead of building one when `Q2_FW_LIBRARY` names it. `run.py` stops if that link makes a library unlike `host.build`'s, or the original compiles to other symbols. Each mutant's object waits for its test on the tmpfs while 256 MB of it is left, and is compiled again for its test after that, so a large file's mutants take longer but can't fill it.
- **Only the tests that reach it:** a test that never runs a mutant's lines sees what the original does. So `run.py` builds the original with gcov's counters and runs each test alone first, and a mutant runs only the tests that ran its lines, and those of the rest of its statement when it runs over several lines (gcov credits such a line only to the runs that took its branch); a test that left no counts at all (it builds the source itself, or runs it in a child) runs for every mutant; a line with no code of its own (a table, a `#define`'s body), a line with a `case` label, as the `switch` jumps there from tests that ran other lines, or a line no test runs, runs them all. Not for a test file that forks (`in_fork`): a child's counts reach the file when the child closes the library, so `run.py` could select for those files too (unmeasured). pytest stops at the first failure and runs the test that killed the last mutant first, as neighbouring mutants mostly fall to the same test, once the original passes its tests backwards as well as forwards. Each run forks from a process that has already imported pytest and `host.py`, and has seconds of CPU, not of the clock, so a loaded machine can't time out a survivor.
- **`CMUT_PYTHON`:** the image's own Python can't load `test/fw` (see [Firmware tests](#firmware-tests)), so `sandbox.sh` mounts the folder `CMUT_PYTHON` names, read-only: a position-independent Python 3.12 with `requirements.txt` and `test/unit/requirements.txt` installed, as `actions/setup-python`'s (`$pythonLocation`). The host suites don't need it.
- **Killing survivors:** each survivor in the `--survivors` file is `=== <id>.c` and its diff against the file, line numbers in the `@@` header; a killed mutant's `reason` in the results names the first test that failed, or the test a crash was in. `report.py --copy` puts the survivors and their lines of the manifest in a folder of their own, so a new test runs against them alone in a minute or two; `CMUT_TEST` mounts another copy of the test in place of the file's own. Some survivors can't be killed: they change nothing a caller can see, or need a failed allocation or another thread.
- **Weekly:** `mutation.yml`'s `cmut` job mutates every wired file on Sundays, with mutmut's run from scratch, and by hand from the Actions tab, each file on a runner of its own, side by side. Each uploads its survivors and results as `c-surviving-mutants-<file>`, and fails only when its score falls under its floor in the job, a little under the score below, or its run stops short: it catches a collapse, not each survivor.

| File              | Its tests                    | Mutants | Tested | Caught | Floor | Four threads |
| ----------------- | ---------------------------- | ------: | -----: | -----: | ----: | -----------: |
| `library_scope.c` | `test/library_scope.py`      |     612 |    427 |  89.0% |   87% |         58 s |
| `chapters.c`      | `test/chapters.py`           |   1,050 |    773 |  92.2% |   90% |   3 min 58 s |
| `mp3_gapless.c`   | `test/mp3_gapless.py`        |   2,069 |  1,101 |  81.1% |   79% |   6 min 44 s |
| `lockscreen.c`    | `test/fw/test_lockscreen.py` |   2,161 |  1,740 |  79.2% |   77% |   4 min 45 s |
| `headset.c`       | `test/fw/test_headset.py`    |   1,701 |  1,429 |  94.0% |   92% |   5 min 30 s |
| `visualizer.c`    | `test/fw/test_visualizer.py` |   2,160 |  1,910 |  91.1% |   87% |   4 min 46 s |
| `onlinematch.c`   | `test/fw/test_onlinematch.py` |   2,433 |  1,988 |  81.4% |   79% |            — |

`visualizer.c`'s floor is 87% where the table's run would give 89%: the Pulsar and Contour styles came after that run, and most of their mutants change a drawing constant (a colour, a width, a spread) that no test of behaviour tells apart. It scores 87.9% now, 2,377 caught of 2,703 tested.

`onlinematch.c` was measured on a GitHub runner, where its run took 13 min 45 s, so it has no desktop time in the table.

The first six files' 9,753 took 27 minutes one file after another, pinned with `CMUT_CPUS` to four threads on two cores of a Ryzen 7 7800X3D desktop, as a 4-vCPU runner's threads are, at a load average under 6. A runner's slower cores could take that past an hour, so the job gives each file a runner of its own and 60 minutes, against 7 for the longest here. Runs with the same tests agree on every mutant. What `test/fw`'s files leave alive is mostly design constants (colours, coordinates, dither tables, waits) that the tests check by relation rather than by value, and lines with no code of their own, which every test runs against. Two looks are sampled by value as well, loosely: `test_lockscreen.py` takes each wallpaper's colour at nine points to within two levels, and `test_visualizer.py` two of Contour's ridgelines at five columns to within 0.2 px, so a glow in the wrong corner or a ripple out of place fails, and an intended change to either look takes those numbers again. The host suites check their limits by relation too, so a mutant that moves one consistently lives: `SCOPE_MAX` one lower for both the scan and the reader, or `chapters_poll`'s reads a tick and bytes a read. `mp3_gapless.c`'s checks from the pilot's branch expect a tag frame too small for LAME's extension to be refused, which the parser now reads as a silent frame, so they stay behind and its score is the suite's as it is.

The order for the rest:

1. The rest of `test/fw`'s files, by size: `navigation.c` and `playback.c` among them. `test/patch.py` takes about 100 seconds a run and needs a stock build, so it can't run per mutant in public CI.
2. `coverflow.c` and the `peq*` files, through `test/coverflow.py` and `test/peq.py`, which need the 32-bit libraries.

## Coverage

Both workflows count what their stock-free runs reach and fail under a floor, and each run's summary has the table.

- **`tools/`:** `tests.yml` runs `test/unit` under [coverage.py](https://coverage.readthedocs.io), every branch counted, and fails under `fail_under` in `pyproject.toml`. The functions with `# pragma: no mutate block` on their def line and the command lines are left out, so the floor is all of the rest.
- **C:** `firmware.yml` runs `test/fw` and the host suites with `test/coverage/cc` first on `PATH`: `cc` with gcov counters, which keeps each compile's counts under `$Q2_COV` when a suite deletes its build folder. [gcovr](https://gcovr.com) reads them, fails under the line and branch floors in the workflow, and uploads the per-line pages as `c-coverage`. The ASan run isn't counted.
- **Floors:** they catch a collapse (a suite or the wrapper that stopped counting), not each change, so they sit a little under the measured figures: the C's are 98% of lines and 87% of branches, under the 98.7% and 88.1% a run on GitHub counts. Raise one by hand when the measured figure is well clear of it. The host suites run only counted in CI; `test/fw` also runs plain under ASan.

```sh
pip install -r requirements.txt -r test/unit/requirements.txt gcovr==8.4
coverage run -m pytest test/unit --basetemp ~/.cache/q2-pytest/unit && coverage report  # needs clang, lld and llvm
export Q2_COV=~/.cache/q2-cov; rm -rf $Q2_COV; mkdir -p $Q2_COV  # counts add up across runs: start empty
PATH=$PWD/test/coverage:$PATH python3 -m pytest test/fw --basetemp ~/.cache/q2-pytest/fw  # and the host suites, the same way
gcovr --root . --filter patch/ --gcov-ignore-errors=source_not_found --html-details ~/.cache/c-coverage.html $Q2_COV
```
