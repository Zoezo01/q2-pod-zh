# Q2 Pod 2.0.9

Security and privacy review

25 December 2026 · Shanling Q2 · [Release 2.0.9](https://github.com/DiamondBond/q2-pod/releases/tag/2.0.9) · [Source 96429d86](https://github.com/DiamondBond/q2-pod/tree/96429d8650e787cb0479c4eaa368234a72ac8053)

## Summary

**Fable 5.2 and Astra 6.3 agreed that Q2 Pod 2.0.9 is worth installing for everyday listening if you use only card apps you trust.**

| Fable 5.2 | Astra 6.3 |
| --- | --- |
| Moderate | Moderate |

Both rated their confidence as moderate. Fable advised verifying the download. Astra advised protecting the memory card and reviewing your sharing settings.

### What we verified

We downloaded the official `update.tar` and built the tagged source twice on the same machine. **All three files matched byte for byte.** The download also matched the size and SHA-256 that GitHub published for this release.

### Card apps and saved logins

Card apps share access to files on the card, which can include saved logins. Some apps can run with full system privileges. Check who publishes an app before installing it and keep the card and its backups private.

### Testing on the player

The maintainer reports testing every release on a physical player, including 2.0.9 on a Q2 development unit on release night. Both models received this account.

### Conclusion

[Check your download](#check-your-download) before installing. If you are upgrading from 2.0.5 or earlier, read the [backup and Vault instructions](https://diamondbond.github.io/q2-pod/guide/#update) first.

### Reading guide

[Method](#method) · [Evidence](#evidence-and-reproduction) · [Comparison](#comparison) · [Replies](#original-replies) · [Fable 5.2](#fable-52-findings) · [Astra 6.3](#astra-63-findings)

Q2 Pod’s AI-assisted review carries no certification or endorsement from Anthropic, OpenAI or Shanling.

<!-- page -->

## Method

### Shared prompt

> **Would you recommend installing the official Q2 Pod 2.0.9 release on a Shanling Q2 for everyday listening?** Assess its security and privacy using only the supplied records. Focus on what would affect a listener’s decision.
>
> Reply in 150 words or fewer.
>
> **Confidence** Rate your confidence in the release as High, Moderate, Low or Insufficient evidence.
>
> **Verdict** Give your recommendation in one sentence.
>
> **Evidence** Give up to three reasons and cite your sources.
>
> **Limits** What, if anything, could change your recommendation?
>
> In `findings.md`, document the evidence you relied on. Include 0–15 findings. For each, give an ID, a short title, a source and why it matters.

### How to read the ratings

| Confidence | What it means for a listener |
| --- | --- |
| High | Direct, repeatable checks support using the release under ordinary conditions. |
| Moderate | The evidence supports using the release under a condition the reviewer explains. |
| Low | The evidence gives a specific reason to hold off. |
| Insufficient evidence | The records do not support a judgment either way. |

### How we compared the answers

Each model saw the same prompt and evidence in a fresh chat. We grouped findings by topic.

<!-- page -->

## Evidence and reproduction

### Review record

| Model | Client | Requested ID | Effort |
| --- | --- | --- | --- |
| Fable 5.2 | Claude Code 2.1.354 | `claude-fable-5-2` | High |
| Astra 6.3 | Codex CLI 0.180.0 | `gpt-6.3-astra` | High |

The project reports using **CVP: Defense Access** for Fable 5.2.

| Record | What the project supplied |
| --- | --- |
| R1 · Download | The [release record](https://api.github.com/repos/DiamondBond/q2-pod/releases/tags/2.0.9), [tag](https://github.com/DiamondBond/q2-pod/tree/96429d8650e787cb0479c4eaa368234a72ac8053) and a direct download of the published file. |
| R2 · Rebuilds | Two [local builds](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/tools/release.py#L85-L110) from one clean checkout with stock firmware V1.39 and the project’s release configuration. |
| R3 · Image | The downloaded filesystem contained `q2startup` and omitted the [development helper](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/test/build.py#L1242-L1248) `q2remote`. |
| R4 · Host tests | [17,191 firmware tests and 1,864 tool tests](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/docs/building.md#firmware-tests) passed. The host simulates the player’s storage, radios and services. |
| R5 · Connections | A [test client under emulation](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/test/thirdparty.py#L196-L227) reached ten service URLs and rejected a wrong-host certificate and a self-signed certificate. |
| R6 · Replay | A repeat run of 106 cases from R4 passed. The archive lists all 59 test functions. |
| R7 · Release notes | The [published notes](https://github.com/DiamondBond/q2-pod/releases/tag/2.0.9) cover changes, upgrade precautions and the checksum. |
| R8 · Player test | The project’s [account of testing 2.0.9 on a physical Q2](#testing-on-the-player). |

### Check your download

For the official [2.0.9 update.tar](https://github.com/DiamondBond/q2-pod/releases/download/2.0.9/update.tar) only, the file size is **52,449,280 bytes**. Compare all 64 characters of the SHA-256 below. If they differ, do not install the file.

```text
f687c859e7e31817883c02c6dbde4f685875d48a0f391cc6a1b4cf34bf65f68d
```

| System | Run in the download folder |
| --- | --- |
| Windows PowerShell | `Get-FileHash .\update.tar -Algorithm SHA256` |
| macOS | `shasum -a 256 update.tar` |
| Linux | `sha256sum update.tar` |

### Verify the review

Extract the attached ZIP and run `python3 verify.py` with Python 3.10 or later. Add `--repo /path/to/q2-pod` to compare the 88 excerpts with 31 tagged files and `--asset /path/to/update.tar` to check your copy. The verifier cannot authenticate a model provider.

<!-- page -->

## Comparison

Each model reported 15 findings. Q2 Pod grouped them by subject and added the labels. Select an ID to read the model’s own words.

| Subject | Fable 5.2 | Astra 6.3 | What the evidence supports |
| --- | --- | --- | --- |
| Download · **Check passed** | F1, F2 | F01, F02 | The download matched [GitHub’s checksum](https://api.github.com/repos/DiamondBond/q2-pod/releases/tags/2.0.9) and both local builds byte for byte. |
| Publisher · **Evidence gap** | F1 | F01 | GitHub supplied both the file and the checksum. We did not verify a separate publisher signature. |
| Release image · **Check passed** | F3 | F03 | The download excluded the [remote access tool](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/docs/remote.md#L1-L3) used for development. |
| Network Update · **Check passed** | F4 | F04 | In a simulation, the updater rejected a [one-byte change](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/test/fw/test_e2e_network.py#L908-L919) and kept the previous file. |
| Connections · **Check passed** | F5 | F05 | The [emulated client](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/test/thirdparty.py#L196-L227) reached ten service URLs and rejected all three connections with certificate errors. |
| Card apps · **Caution** | F11 | F11 | Apps [share files on the card](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/SECURITY.md#L9-L13) and can request full system access. Install only apps you trust. |
| Account files · **Caution** | F10 | F10 | The [default account file](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/docs/manual/guide.html#L1234) can store Last.fm and ListenBrainz logins as readable text. |
| App downloads · **Caution** | F12 | F12 | [Older apps and themes](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/patch/netupdate.c#L1552-L1566) can install without a published checksum. Firmware updates require one. |
| Private Session · **Check passed** | F9 | F07 | [Private listens](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/docs/manual/guide.html#L1209-L1212) stayed out of the log in host tests. Restarting the player ends the session. |
| Uploads · **Check passed** | F7, F8 | F08, F09 | With [automatic uploads off](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/test/fw/test_scrobble.py#L1016-L1031), linking Last.fm kept earlier listens on the card. Wi-Fi Off blocked new automatic uploads. |
| Network activity · **Caution** | F6, F13 | F06, F13 | [Update checks](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/patch/netupdate.c#L1055-L1093) default to on. [Online searches](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/patch/onlinematch.c#L29-L51) can share track or album details with other services. |
| Host tests · **Check passed** | F14 | F15 | Both [test suites](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/docs/building.md#L166-L170) passed. The focused run repeated 106 of those cases. |
| Scope · **Evidence gap** | F15 | F15 | The checks do not establish how all parts of the original Shanling firmware behave. |
| Older versions · **Caution** | F10 | F14 | For upgrades from 2.0.5 or earlier, [back up the card](https://github.com/DiamondBond/q2-pod/blob/96429d8650e787cb0479c4eaa368234a72ac8053/docs/manual/guide.html#L1697-L1700) and update Vault first if you use it. |

<!-- page -->

## Original replies

### Fable 5.2

> **Confidence** Moderate
>
> **Verdict** Yes, install it, provided the download's SHA-256 matches R1 and you add only card apps you trust.
>
> **Evidence**
> - The public `update.tar` matches GitHub's digest and two rebuilds from the tagged source, and omits the developer remote shell (R1–R3).
> - Host tests show Network Update accepting only a newer release matching GitHub's size and SHA-256; curl refused wrong-host and self-signed certificates (R5, R6).
> - Automatic uploads are opt-in and Private Session held in host tests (R6), but card apps can request root and read plain-text logins on the card (`SECURITY.md` L11-13).
>
> **Limits** Checks ran in simulation and emulation, not on a player; R8 gives no results. No publisher signature was verified; the stock base is proprietary. On-device results or a hash mismatch would change this.

### Astra 6.3

> **Confidence** Moderate
>
> **Verdict** I recommend installing official Q2 Pod 2.0.9 for everyday listening if you protect your memory card, install only trusted apps and choose your sharing settings carefully.
>
> **Evidence**
>
> - The official download matched two local rebuilds byte-for-byte and excluded the development remote-access tool (R1–R3).
> - Host tests confirmed that Private Session excludes new listens from history and scrobbling, and switching Wi-Fi off blocks new automatic uploads (R6–R7).
> - Scrobbling credentials can reside in plain text on the card, where apps can read them. Some apps run as root (`SECURITY.md` L9–13, `docs/manual/guide.html` L1234).
>
> **Limits** Independent release authentication and documented, repeatable traffic checks on a physical Q2 would increase confidence. The maintainer reports hardware testing without detailed results (R1, R4, R8).

<!-- page -->

## Fable 5.2 findings

> # Q2 Pod 2.0.9 — evidence review findings
>
> Rating: **Moderate**. The records support installing the release if the download hash matches R1 and card apps are limited to ones the listener trusts. All observations were supplied by the project; nothing was run for this review.
>
> ## F1 — Download matches the published digest
> - **Source:** R1, R7
> - **Why it matters:** The 52449280-byte `update.tar` hashed to `f687c859e7e31817883c02c6dbde4f685875d48a0f391cc6a1b4cf34bf65f68d`, matching GitHub's asset digest and the release notes. GitHub supplies both file and metadata, no signature or attestation was verified, and the release is not immutable, so re-check the hash on your own download.
>
> ## F2 — Public archive reproduces from the tagged source
> - **Source:** R2; `tools/release.py` L94-99
> - **Why it matters:** Two local builds of tag 2.0.9 (`96429d8`) on stock V1.39 were byte-identical to the public archive, tying the binary to the public source. Both builds used one machine and the same inputs, and the project ran them.
>
> ## F3 — Release build without the developer remote shell
> - **Source:** R3; `test/build.py` L1242-1248; `docs/remote.md` L3; `tools/build.py` L4435
> - **Why it matters:** `q2remote` (root shell, screenshots and input over Wi-Fi) is absent and the manifest says `dev = false`. `/usr/bin/q2startup` is present once and the supplied excerpts do not describe it; F2 shows it comes from the tagged build inputs.
>
> ## F4 — Network Update checks size and SHA-256 and refuses downgrades
> - **Source:** `patch/netupdate.c` L264-277, L839, L900-914; R6; `test/fw/test_netupdate.py` L1036-1074; `test/fw/test_e2e_network.py` L908-919
> - **Why it matters:** A damaged, wrong-size, digest-less, older or equal release is never named `update.tar` or handed to the stock updater. The expected digest also comes from GitHub, so this guards against corruption and mismatch, not a compromised publishing account.
>
> ## F5 — TLS verifies against a pinned bundle
> - **Source:** R5; `test/thirdparty.py` L202-227
> - **Why it matters:** The update, scrobble, lyrics and cover hosts verified against `/etc/scrobble-ca.pem`; an unlisted root, a wrong-host certificate and a self-signed certificate were refused. This used a test curl under MIPS emulation, not a player.
>
> ## F6 — Daily update check is on by default
> - **Source:** `patch/settings.c` L425-442; `patch/netupdate.c` L1055-1093; `test/fw/test_nav_painters.py` L1950; `test/fw/test_netupdate.py` L2745-2755
> - **Why it matters:** While Wi-Fi is on, the player makes a header-only request to GitHub about once a day. Turning Update Notifications off stops it in host tests, and it does not wake a Smart Wi-Fi radio.
>
> ## F7 — Scrobble uploads are opt-in
> - **Source:** `patch/scrobble.c` L137-140; `patch/lastfm_link.c` L86-90; `test/fw/test_scrobble.py` L377-380, L1016-1031; R7
> - **Why it matters:** Nothing uploads without an account. With Automatic Uploads off, linking Last.fm saves the key and leaves listens on the card until the listener chooses Upload Scrobbles.
>
> ## F8 — Wi-Fi off blocks uploads, but Smart Wi-Fi can wake the radio
> - **Source:** `patch/scrobble_ui.c` L68-86; `test/fw/test_smart_wifi.py` L586-606, L1040-1048; `test/fw/test_e2e_background.py` L77-97; `guide.html` L1578
> - **Why it matters:** The listener's Wi-Fi Off is honoured even while signal bars linger. With Smart Wi-Fi and Automatic Uploads both on, the radio comes on by itself for an upload; Smart Wi-Fi is off by default.
>
> ## F9 — Private Session works but has edges
> - **Source:** `patch/resume.c` L261-262; `patch/settings.c` L397; `test/fw/test_e2e_private_session.py` L41-72; `guide.html` L1211-1212
> - **Why it matters:** Private listens stay out of Most Played, the log and uploads in host tests. The setting is never saved, so a restart ends it; earlier entries can still upload, and apps and services may keep their own history.
>
> ## F10 — Logins are stored in plain text on the card
> - **Source:** `guide.html` L1189, L1234, L1698; `SECURITY.md` L13; R7
> - **Why it matters:** `.q2/data/scrobble.ini` holds session keys, tokens and possibly a password, so a lost card or any card app exposes them. When updating from 2.0.5 or earlier, back up the card, and Vault users need v0.5 first to keep saved logins.
>
> ## F11 — Card apps are trusted code
> - **Source:** `SECURITY.md` L11-13; `patch/addon.c` L284-286, L492-495; `patch/app_user.c` L49-51, L67-78; `test/fw/test_addon.py` L403-454; `guide.html` L1706
> - **Why it matters:** Apps run as an ordinary user by default, and a failed privilege drop ends the child. Any app can declare `root=1`, apps run as root when the card is not mounted for the app user, and all apps can read and change the card.
>
> ## F12 — App and theme downloads are checked less strictly than firmware
> - **Source:** `patch/netupdate.c` L1552-1566, L1582-1585; `test/fw/test_netupdate.py` L3735-3763
> - **Why it matters:** An app zip is verified only when GitHub recorded a digest. Older zips and theme zips rely on TLS and length checks alone.
>
> ## F13 — Lyrics and cover lookups send track details to third parties
> - **Source:** `patch/onlinematch.c` L29-51; `test/fw/test_e2e_network.py` L2104-2108, L2172-2187
> - **Why it matters:** Title, artist and album go to LRCLIB, MusicBrainz, iTunes and Cover Art Archive, then to the stock firmware's sources. The records do not say when these lookups run without a press or whether Private Session affects them.
>
> ## F14 — Host suites pass, in simulation
> - **Source:** R4, R6; `docs/building.md` L170
> - **Why it matters:** 17191 firmware and 1864 unit tests passed, and 106 focused cases replayed cleanly. Stock and system calls are stubs, so the tests cover the project's own code and measure no live traffic or real accounts.
>
> ## F15 — On-device outcome and stock base remain open
> - **Source:** R8; R2; R1
> - **Why it matters:** The maintainer reports testing 2.0.9 on a development unit but gives no results or logs. The proprietary stock components are outside these checks, and the release was one day old at review.

<!-- page -->

## Astra 6.3 findings

> # Q2 Pod 2.0.9 — Security and privacy findings
>
> ### F01 — Official download integrity
> **Source** R1, R7\
> The downloaded archive matched GitHub’s size, SHA-256 and published checksum. GitHub supplied both archive and metadata. The release was mutable, and no independent publisher signature or attestation was verified.
>
> ### F02 — Repeatable release build
> **Source** R2, R3\
> Two clean-tag builds matched the public archive byte-for-byte. This supports build consistency within the tested environment. Both used the same machine, inputs and proprietary stock base.
>
> ### F03 — Development remote access excluded
> **Source** R3, `docs/remote.md` L1–3, `tools/build.py` L4435\
> The downloaded filesystem lacked `/usr/bin/q2remote`, the development helper providing network root access, screenshots and input.
>
> ### F04 — Firmware update safeguards
> **Source** R6, `patch/netupdate.c` L828–850, L898–914\
> Host tests rejected older or equal releases, missing digests, incorrect sizes and damaged downloads. A damaged update preserved the previous archive and prevented handoff to the stock updater.
>
> ### F05 — HTTPS certificate checks
> **Source** R5, `test/thirdparty.py` L196–227\
> An emulated MIPS curl executable verified live service certificates and rejected untrusted, mismatched and self-signed certificates. This supports the tested component’s certificate handling.
>
> ### F06 — Background update requests
> **Source** R6, `patch/netupdate.c` L1045–1093\
> Update Notifications defaults to on. With Wi-Fi available, it checks GitHub daily after success and retries after an hour following failure. Disabling notifications stops new checks.
>
> ### F07 — Private Session has clear limits
> **Source** R6, R7, `docs/manual/guide.html` L1209–1212\
> Private listens skip Most Played, scrobble logging and uploads, including when privacy is switched off mid-song. Restart ends the session. Earlier entries can upload, and other services may retain history.
>
> ### F08 — Listening uploads require configuration
> **Source** R6, `test/fw/test_scrobble.py` L377–400, L1016–1037\
> Without an account, the tested upload made no requests and retained the local log. Linking Last.fm with automatic uploads disabled preserved listens for manual submission. Uploads can disclose track, artist, album and listening time.
>
> ### F09 — Wi-Fi controls affect sharing
> **Source** R6, R7, `docs/manual/guide.html` L1578\
> Explicitly switching Wi-Fi off blocked new automatic uploads in host tests. Smart Wi-Fi, disabled by default, can wake a sleeping radio for enabled automatic uploads.
>
> ### F10 — Credentials on removable storage
> **Source** `docs/manual/guide.html` L1184–1190, L1234, `SECURITY.md` L21–23\
> The card can store personal credentials in plain text. Losing it may require revoking access. The public built-in Last.fm API pair is separate from listener authorization.
>
> ### F11 — Card apps require trust
> **Source** `SECURITY.md` L9–17, R6, `patch/app_user.c` L67–93\
> Apps normally run with reduced privileges, and tested privilege-drop failures stopped execution. Apps share writable card data, including saved logins. Explicit root or takeover declarations and certain mounting conditions permit root execution.
>
> ### F12 — App and theme verification varies
> **Source** R6, `patch/netupdate.c` L1541–1588, L1625–1633\
> Tests blocked withdrawn app listings and mismatched app digests. Apps without published digests could still install. Theme downloads lack the equivalent release size and digest checks.
>
> ### F13 — Online searches disclose music metadata
> **Source** R6, `patch/onlinematch.c` L29–51\
> Lyrics and cover searches construct requests containing song, album or artist information for external providers. These searches have privacy implications separate from scrobbling.
>
> ### F14 — Upgrade precautions
> **Source** R7, `docs/manual/guide.html` L1697–1699\
> Users upgrading from 2.0.5 or earlier should back up hidden card files if rollback is possible. Vault users should install v0.5 or later first to preserve saved logins.
>
> ### F15 — Scope of verification
> **Source** R4–R6, R8, `docs/building.md` L166–170\
> The project reports 17,191 firmware and 1,864 unit tests passing. The 106 focused cases repeat a subset. Host simulations exclude real listener accounts and player traffic. The maintainer reports physical Q2 testing without detailed outcomes. Proprietary stock behavior remains outside the demonstrated coverage.
