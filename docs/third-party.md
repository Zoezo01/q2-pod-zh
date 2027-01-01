# Third-party components

Shanling built the rootfs's open-source libraries and programs years before V1.39 shipped: its OpenSSL is from March 2020, its libpng from 2009. `tools/thirdparty.py` rebuilds ten of them from upstream releases and `tools/build.py` installs the results in place of stock's, under stock's own file names, so every symlink and every program's `DT_NEEDED` reaches the new copy. Nothing prebuilt is committed: the script fetches pinned sources, checks their SHA-256, compiles them and caches the output under `~/.cache/q2-thirdparty`.

| Component      | Stock            | Rebuilt                | Files replaced                                                                                     |
| -------------- | ---------------- | ---------------------- | -------------------------------------------------------------------------------------------------- |
| OpenSSL        | 1.1.1f           | 1.1.1w                 | `usr/lib/libssl.so.1.1`, `usr/lib/libcrypto.so.1.1`, `usr/lib/engines-1.1/{afalg,capi,padlock}.so` |
| curl           | 7.73.0 (OpenSSL) | 8.24.0 (mbedTLS 3.6.8) | `usr/lib/libcurl.so.4.7.0`                                                                         |
| zlib           | 1.2.11           | 1.4                    | `usr/lib/libz.so.1.2.11`                                                                           |
| SQLite         | 3.19.3           | 3.55.0                 | `usr/lib/libsqlite3.so.0.8.6`                                                                      |
| libpng         | 1.2.37           | 1.2.59                 | `usr/lib/libpng12.so.0.37.0`                                                                       |
| libjpeg        | IJG 7            | libjpeg-turbo 3.2.2    | `usr/lib/libjpeg.so.7.0.0`                                                                         |
| ntfs-3g        | 2017.3.23        | 2026.12.17             | `usr/bin/ntfs-3g`, `usr/lib/libntfs-3g.so.88.0.0`                                                  |
| BusyBox        | 1.31.1           | 1.38.0                 | `bin/busybox`                                                                                      |
| wpa_supplicant | 2.9              | 2.12.2                 | `usr/sbin/wpa_supplicant`, `usr/sbin/wpa_cli`, `usr/lib/libwpa_client.so`                          |
| FFmpeg         | 4.2.2            | 4.2.11                 | `usr/bin/ffmpeg`, the eight `usr/lib/lib{av,sw}*.so.*` libraries                                   |

A library keeps stock's file name whatever its version: `libz.so.1.2.11` holds zlib 1.4. The repack keeps every stock inode's name and metadata (`tools/build.py` checks it), and nothing reads the name past the soname link. The build's `manifest.json` lists each replaced file under `thirdparty`, with its stock and new SHA-256, and each component's version.

## Toolchain

Stock was compiled with Codescape GNU Tools 2020.06-01 for MIPS MTI Linux (GCC 9.3.0, glibc 2.28), as FFmpeg's banner and glibc's version string say. That toolchain's download host no longer answers, so `tools/thirdparty.py` builds one like it from source with [crosstool-NG](https://crosstool-ng.github.io/) (`CTNG`, the pinned release, and `CTNG_CONFIG`, its configuration): GCC 9.5, glibc 2.28, binutils and Linux 5.10's headers, each fetched by crosstool-NG and checked against the digest its release carries. glibc is the rootfs's version, so nothing built with it asks for a symbol the Q2's glibc lacks. GCC is configured with the defaults stock's ELF headers show: `--with-nan=2008` (the 2008 NaN encoding, and so `ld-linux-mipsn8.so.1`), `--with-fp-32=64` (64-bit FP registers) and `--with-mips-plt` (programs that are not position-independent).

Every component is compiled with `ARCH` (`-EL -march=mips32r2 -mabi=32 -mhard-float -mfp64 -mnan=2008 -mabs=2008`), which gives stock's ELF header flags (`0x70001407` for a library, `0x70001405` for a program) and FP ABI (hard float, 32-bit CPU, 64-bit FPU). A NaN-encoding or FP-ABI mismatch would not load. It also has `-fstack-protector-strong`: a function that keeps an array on the stack checks a guard value before it returns, so a write past the array ends the program (`__stack_chk_fail`, which stock's glibc has, as its own `ntpdate` uses it) and never returns through what was written. It costs 0.9% in the components' size. Q2 Pod's own programs (`q2video`, `q2mpris`, `q2boot`, `q2startup` and a `--dev` build's `q2remote`) are compiled with it too (`compile_helper`, `tools/build.py`), 0.9 KB between them.

The toolchain's own glibc is only linked against: the rootfs keeps stock's. The payload and the helper programs (`compile_helper` in `tools/build.py`) are built with clang and lld against the stock libraries alone. Only `tools/thirdparty.py` needs this toolchain.

## The build step

`install` in `tools/thirdparty.py`, called from `tools/build.py` just before the rootfs is packed:

1. builds each component in `INSTALL` (with its dependencies) unless the cache has it, stripping each file;
2. unpacks the stock rootfs and runs `check_abi` (below), stopping the build on any problem;
3. swaps each stock inode's contents for the rebuilt file.

The toolchain is at `~/.cache/q2-thirdparty/toolchain`, built once for a `CTNG` and `CTNG_CONFIG`. A component is cached at `~/.cache/q2-thirdparty/out/NAME-VERSION-KEY`. The key hashes the source's SHA-256, the recipe function's text and that of the helpers and constants it names, the toolchain's pin and configuration, the flags and each dependency's key, so editing a recipe rebuilds that component and those built on it, and nothing else. Builds use every CPU (`Q2_THIRDPARTY_JOBS` sets another count). With 16 jobs a first build takes about a quarter of an hour, five minutes of it the toolchain; a cached one adds seconds. It needs the network, some 6 GB of disk while the toolchain compiles, and what crosstool-NG's configure and the recipes ask for: a C and C++ compiler, make, autoconf, automake, libtool, m4, bison, flex, texinfo, gawk, patch, perl, python3, cmake, pkg-config, the curses headers, and bzip2, xz, unzip, file and which.

`-ffile-prefix-map`, `SOURCE_DATE_EPOCH` (each release's own date) and `TZ=UTC` keep build paths and dates out of the bytes, so two builds give the same `update.tar`. OpenSSL's `compiler:` string and FFmpeg's configuration line would name the cache's path: OpenSSL's recipe names its compiler without a directory, FFmpeg's rewrites the path in `config.h`, a key leaves the path out (FFmpeg's line names its dependencies' folders), and `replacements` stops the build if an installed file still holds it. So the cache can be anywhere (`Q2_THIRDPARTY_CACHE`): two caches at different paths, each built from nothing, give the same 25 files. ponytail: a folder under `out` whose key no recipe gives any more stays until it is deleted by hand.

```sh
python3 tools/thirdparty.py build [NAME...]   # build or reuse components, print where each is
python3 tools/thirdparty.py check STOCKFS     # check_abi of the replacements against an unpacked stock rootfs
python3 test/thirdparty.py BUILD QEMU_MIPSEL  # the replaced programs and libraries, run in a chroot of BUILD's rootfs
```

## The ABI check

`check_abi` reads every ELF file in the stock rootfs with `readelf`: its flags and FP ABI, its `DT_NEEDED` and run path, and its dynamic symbols. For each replacement it requires stock's flags and FP ABI. Then, with the replacements in place, it resolves every file's undefined symbols through its `DT_NEEDED` closure, as `ld.so` does: a versioned import (`curl_easy_init@CURL_OPENSSL_4`) must find that version, and an imported data object must keep its size (a copy relocation would truncate it). Problems stock already has (a plugin that imports from its host program, `libbtctl.so`'s undeclared GLib imports) are subtracted, so what is left is what a replacement broke. Any problem stops the build with the file and symbol.

`test/thirdparty.py` then checks that each replacement has the stack guard and runs the results under `qemu-mipsel`: each program's version, `busybox --list` against stock's, its output against stock's ([BusyBox](#busybox)), `ld.so --list` on demo, hciplayer, bluetoothd, bluealsa, wpa_supplicant, ntpdate, shairport, ffmpeg, display_logo and ntfs-3g, a libpng and zlib program, a program that makes demo's libjpeg calls through the new library and stock's, ntfs-3g on NTFS, FAT and blank images, SQLite's FTS3 and R\*Tree, and an FFmpeg decode, stack, scale and encode like the payload's art paths. For TLS, the curl tool built beside libcurl verifies every host the firmware's own requests go to (GitHub and the asset host a download is redirected to, Last.fm, ListenBrainz, and lyrics' and covers' hosts) against `/etc/scrobble-ca.pem`, and refuses a wrong host, a self-signed certificate and example.com, whose root that bundle does not pin (against the host's bundle it verifies).

## Components

### OpenSSL

1.1.1w is the last 1.1.1 release: same sonames, same symbol versions (`OPENSSL_1_1_0` to `OPENSSL_1_1_1`). Configured as stock was (`linux-generic32`, no assembly, `-O3`, `OPENSSL_USE_NODELETE`), with `OPENSSLDIR` `/etc/ssl` (where the rootfs keeps `openssl.cnf`, which loads no module) in place of stock's build-host path. It leaves out what no program in the rootfs calls (`OPENSSL_OMIT`): binary-field elliptic curves, SM2, DTLS, CMS, time stamping and certificate transparency. Each takes its exports with it, so `check_abi` would stop the build if anything imported one (stock's libcurl imports SRP, which is why SRP stays). demo uses it for MD5, SHA-1, HMAC, DES and Base64; wpa_supplicant for EAP's TLS; ntpdate, shairport and libavformat too.

### curl and mbedTLS

curl needs OpenSSL 3 now (`lib/vtls/openssl.c` refuses an older one), and the rootfs's other programs need 1.1.1. libcurl 8.24.0 therefore does its TLS with mbedTLS 3.6.8 (the long-term-support branch), linked into `libcurl.so` statically: version scripts keep every mbedTLS symbol out of libcurl's exports, so it cannot clash with OpenSSL 1.1.1 in the same process. The symbols stay versioned `CURL_OPENSSL_4`, the version demo imports (`--enable-versioned-symbols=OPENSSL_`).

- **Dates.** mbedTLS is built without `MBEDTLS_HAVE_TIME_DATE`, so it checks no certificate's validity dates. The Q2's clock may never have been set, and past 2038 its 32-bit `time()` wraps ([internals: 2038](internals.md#2038)). A chain must still reach a root in the caller's `CURLOPT_CAINFO` and name the host. The payload sets no `CURLOPT_SSL_CTX_FUNCTION`: libcurl would hand a callback mbedTLS's configuration, not an OpenSSL `SSL_CTX`.
- **Features.** Protocols are `http`, `https` and `file`, the schemes demo's strings and the payload name (stock had 18 more, among them FTP, SMB, TFTP, IMAP and telnet). No NTLM, Kerberos, SPNEGO, DNS over HTTPS, Alt-Svc, MIME posts or `.netrc`: demo imports only `curl_easy_*`, `curl_slist_*` and `curl_global_init`, and none of its 67 `curl_easy_setopt` calls sets an option of theirs, or one only OpenSSL takes (a cipher list, an engine, a client certificate). IPv6, the threaded resolver, zlib, cookies, proxies and Unix sockets stay.
- **mbedTLS's configuration** (`MBEDTLS_UNSET`): a TLS 1.2 and 1.3 client. No server side, DTLS, renegotiation, PSK key exchanges, static ECDH, CCM, Camellia, ARIA, DES or the small and Brainpool curves. TLS 1.0 and 1.1 are gone, as in every current TLS library: a server that offers nothing newer fails to connect.

### zlib

1.4 keeps the soname `libz.so.1` and the `ZLIB_1.2.*` symbol versions. Its consumers include hciplayer, libpng, libavcodec, libcurl and libtag.

### SQLite

3.55.0 with stock's options (FTS3, R\*Tree, synchronous FULL, the system allocator), without the JSON functions and extension loading, which 3.19.3 did not build in and nothing calls. demo uses four functions (`sqlite3_open`, `_exec`, `_close`, `_free`). A database written by 3.55.0 is still read by 3.19.3: the file format is the same, as long as nothing turns on a newer feature such as `STRICT` tables.

### libpng

1.2.59, the last 1.2 release (`libpng12.so.0`, symbol version `PNG12_0`). demo reads PNGs through it.

### libjpeg-turbo

3.2.2, in place of the Independent JPEG Group's libjpeg 7 from June 2009. `WITH_JPEG7` gives libjpeg 7's structures, soname (`libjpeg.so.7`) and symbol version (`LIBJPEG_7.0`). demo reads and writes covers through 16 of its functions, and `display_logo` draws the boot logo through 8 of the same. The build has the library alone: no TurboJPEG API and no SIMD, whose MIPS code is for Loongson's 64-bit cores. Colour in a picture with subsampled chroma can differ from stock's by a shade: libjpeg 7 enlarges chroma in its DCT, libjpeg-turbo by interpolation.

Shanling had changed libjpeg 7, and those changes are gone. `jpeg_start_decompress`, on a picture stored in several scans, read `MemFree` for each row past a scan's 125th; at 5,000 kB or less it ran `echo 3 > /proc/sys/vm/drop_caches`, and gave the picture up if that freed nothing. Q2 Pod keeps such a picture from demo's libjpeg when it is over 1024 px on a side (`big_picture` in `patch/coverflow_art.c`), so one that gets there holds 6 MB of coefficients at most. The other function Shanling added, `jpeg_stdio_buffer_src`, has no caller in the rootfs.

### ntfs-3g

2026.12.17, with its own FUSE and without ACLs, as stock's. `q2mount` and the scripts in `etc/mdev` run it as root on every card and USB drive before they try `mount`, so it reads the first sectors of FAT and exFAT cards too, and has to refuse them. It is built without plugins: stock looked for them in a folder of its build host. Upstream's library is `libntfs-3g.so.93`; ours is built as `.so.88`, stock's soname, which only ntfs-3g links. The other programs of the release (`mkntfs`, which `test/thirdparty.py` uses, and `ntfsfix`) stay out of the rootfs.

### BusyBox

1.38.0 from `defconfig`, less every applet stock does not have and plus those defconfig leaves off, so `busybox --list` is stock's 274 applets exactly (`BUSYBOX_APPLETS`; the recipe stops if the built table differs). Dynamically linked, as stock's. Where defconfig's applets would not do what stock's do, the recipe takes stock's side (`BUSYBOX_UNLIKE`): the shell looks a command up along `PATH` (defconfig's would run its own applet first, over a card app's own `tar` or `wget`), `wget` does HTTPS itself (defconfig's first tries an `openssl` program, which the rootfs does not have, and then fails), and `lsmod` prints its heading and the kernel's taint. `test/thirdparty.py` runs it and stock's on the same input and requires the same output for what the firmware reads back (the update's `tar xvf`, `unzip -l -qq`, the `printf "%-256s"` that marks the next boot, a `date` as stock sets one, `ps`'s and `lsmod`'s headings) and for a file fetched by `wget` over HTTPS. `hwclock` keeps `-s`, `-w` and `-u`. ponytail: stock's `.config` is not in the rootfs, so parity is what those comparisons, the applet list and each applet's usage text show; an applet nothing in the firmware runs may still differ in a detail (`date -R` writes `+0000` where 1.31.1 wrote `UTC`).

### wpa_supplicant

2.12.2, with the features stock 2.9's strings and its `-h` show: nl80211, wext and wired drivers, WPA2 and WPA3 (SAE, OWE), WEP, the common EAP methods over OpenSSL, WPS, 802.11r, Hotspot 2.0, AP and mesh modes, TDLS, FILS, autoscan and bgscan, a debug file and matched interfaces (`WPA_CONFIG`). No D-Bus, P2P or DPP, which stock did not have either. `wifi_connect.sh` starts it with `-Dnl80211 -i -c -B`; demo talks to it through its control socket (its own copy of `wpa_ctrl`) and `wpa_cli`, both stable across releases. It links stock's libnl 3 (`libnl-3.so.200`, `libnl-genl-3.so.200`); libnl 3.5.0 is built only to compile and link against.

`WPA_RECONNECT` in `tools/thirdparty.py` adds [Smart Wi-Fi’s first scan](internals.md#smart-wi-fi) to the pinned source. Each insertion must match exactly once. The channel stays in RAM because `SAVE_CONFIG` can write `initial_freq_list` into the shared network file, which stock 2.9 cannot parse. `WPA_WPA3` adds [WPA3-only networks](internals.md#wi-fi-security) the same way.

### FFmpeg

4.2.11, the last 4.2 point release, with stock's configuration (`FFMPEG_CONFIG`, buildroot's). A 4.2 point release keeps every library's version (libavcodec 58.54.100 and the rest), so their exports match. In the rootfs only `/usr/bin/ffmpeg` and the FFmpeg libraries themselves use them; the payload runs `/usr/bin/ffmpeg` to decode cover art, playlist mosaics, the boot logo and chapters, and a card app may link the libraries.

## Not replaced

- **hciplayer's FFmpeg and OpenSSL.** hciplayer is Shanling's MPlayer 1.3.0 with FFmpeg and OpenSSL 1.0.1 linked in statically, and Q2 Pod patches its code in place (`tools/peq.py`). Its decoders cannot be swapped without Shanling's sources. They parse every file played.
- **BlueZ 5.66.** Shanling's bluetoothd is not upstream BlueZ: it carries SyncLink code, and it reads and writes `libbtctl.so`'s globals (`g_play_status`, `g_track_meta`, `g_synclink_mode`) and calls its `bluez_main`. Shanling has published no source for these changes, so an upstream bluetoothd would lose them. `libbluetooth.so.3` is left with it.
- **glibc 2.28.** Every program in the rootfs links it. A newer glibc would need every stock program and library to keep working against it, with nothing to test most of them on but the device.
- **The Linux kernel (5.10).** It is Shanling's, with drivers for the X2000 SoC, its codec and its Wi-Fi and Bluetooth chips, and they publish no source.
- **shairport 1.1.1** (AirPlay receiver) and **TagLib 2.0.1.** Both carry Shanling's changes (`1.1.1-22-shanling`; `taglib_album_picture`, `taglib_tag_mqaflag` and others in `libtag_c.so`), and Shanling has published no source for them.
- **The UPnP library** behind DLNA is linked into Shanling's `libdmr.so`.
- **The rest**, unchanged: ntpdate 4.2.8p15, D-Bus 1.12.24, GLib 2.74.4, PCRE2 10.42, expat 2.5.0, libiconv 1.15, ncurses 6.0, readline 6.3, alsa-lib 1.1.6, BlueALSA 4.0.0 (which Q2 Pod patches), libsamplerate 0.1.8, FDK AAC 2.0.2, libnl 3.5.0 and Shanling's own libraries.

Three of the rebuilt components are the last release of a line nothing newer replaces with the same ABI, so advisories published after them stay open:

- **OpenSSL 1.1.1w** (September 2023). OpenSSL 3 has a new soname (`libssl.so.3`), so moving to it means rebuilt or patched consumers, demo among them. libcurl no longer uses OpenSSL; what does is demo's hashing, wpa_supplicant's EAP, ntpdate, shairport, and FFmpeg's `https`.
- **FFmpeg 4.2.11.** A maintained FFmpeg has new sonames and a changed command line, so it means rechecking every command line the payload runs and making room in the rootfs.
- **libpng 1.2.59.** libpng 1.6 has another ABI (`libpng16.so.16`) that demo does not link.

mbedTLS shows in no version string (libcurl links it statically): check its advisories when bumping curl.

## Bumping a version

1. Change the component's entry in `SOURCES` (version, URL, SHA-256). Check the release's signature first (the keys are below) and take the SHA-256 from the verified file.
2. If the library's real file name changed (`libcurl.so.4.8.0`), change its `INSTALL` entry's right-hand side. The left-hand side is stock's name and stays.
3. `python3 tools/thirdparty.py build NAME`, then a build and `test/thirdparty.py` on it. `check_abi` stops the build if the new release drops a symbol something imports.
4. Update the table at the top and this page's notes on the component, and add a line to [changelog.md](changelog.md).

What the pinned releases verify against:

| Source         | Signed by                                  | Fingerprint                                         |
| -------------- | ------------------------------------------ | --------------------------------------------------- |
| OpenSSL        | OpenSSL OMC                                | `EFC0 A467 D613 CB83 C7ED 6D30 D894 E2CE 8B3D 79F5` |
| curl           | Daniel Stenberg                            | `27ED EAF2 2F3A BCEB 50DB 9A12 5CC9 08FD B71E 12C2` |
| zlib           | Mark Adler                                 | `5ED4 6A67 21D3 6558 7791 E2AA 783F CD8E 58BC AFBA` |
| wpa_supplicant | Jouni Malinen                              | `EC4A A0A9 91A5 F246 4582 D52D 2B6E F432 EFC8 95FA` |
| FFmpeg         | FFmpeg release signing key                 | `FCF9 86EA 15E6 E293 A564 4F10 B432 2F04 D676 58D8` |
| libpng         | Glenn Randers-Pehrson                      | `8048 643B A2C8 40F4 F92A 195F F549 84BF A16C 640F` |
| libjpeg-turbo  | The libjpeg-turbo Project                  | `0338 C8D8 D9FD A62C F9C4 21BD 7EC2 DBB6 F4DB F434` |
| BusyBox        | Denys Vlasenko                             | `C9E9 416F 76E6 10DB D09D 040F 47B7 0C55 ACC9 965B` |
| libnl          | Thomas Haller                              | `49EA 7C67 0E08 50E7 4195 14F6 29C2 366E 4DFC 5728` |
| crosstool-NG   | Chris Packham                              | `721B 0FB1 CDC8 318A EBB8 88B8 09F6 DD5F 1F30 EF2E` |
| SQLite         | the SHA3-256 on sqlite.org's download page |                                                     |
| mbedTLS        | the SHA-256 in the GitHub release notes    |                                                     |
| ntfs-3g        | the SHA-256 in the GitHub release notes    |                                                     |
