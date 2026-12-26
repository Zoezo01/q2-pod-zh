# Standard release procedure

Before packaging, check that the [Last.fm build file](building.md#build) has both `API_KEY` and `API_SECRET`. The release requires both. Keep the file outside the checkout at `~/.config/q2-pod/lastfm.ini` or point `Q2_LASTFM` at it.

To prepare a release, bump `VERSION` in `tools/build.py` (and set `BETA` there to the beta number for a pre-release, 0 for the release itself) and add a `- **<version>**` entry to the top of `docs/changelog.md` (or use the one already open there), then commit both, since packaging refuses uncommitted build inputs. Packaging turns that entry into the release notes (the bold version heading, then one bullet a sentence) and fails without it, or when it isn't the newest entry. Keep the proprietary stock ZIP local. Use the Python environment with `requirements.txt`
installed for these commands:

```sh
python3 tools/release.py package 'Q2 Firmware V1.39.zip' --out /tmp/q2-release
python3 test/release.py
# Create or update the draft and verify the uploaded firmware.
python3 tools/release.py upload /tmp/q2-release
# Same, then publish after verification.
python3 tools/release.py upload /tmp/q2-release --publish
```

Packaging builds the third-party components on a machine that has not built them (the network, and about a quarter of an hour: [third-party.md](third-party.md#the-build-step)), and its suites include `test/thirdparty.py`, which needs bwrap, qemu-mipsel and the network. Packaging also rebuilds the user guide from `docs/manual/guide.html` as PDF, EPUB and Markdown (needs Chromium, `pdftotext` and `pandoc`). `upload --publish` puts them in the guide's own release, tagged `guide`, made once as a pre-release so it is never Latest, since the README links `releases/tag/guide` and `releases/download/guide/Q2-Pod-User-Guide.pdf`. A version's release carries `update.tar` alone.

Packaging requires a fresh output directory, builds the update twice, runs the shared MIPS
suite and asset checks on the first build, and compares the two builds' update.tar bytes. The checks
run in separate processes, up to four at once by default. Set `Q2_JOBS=1` to run them
one at a time. Packaging writes
update.tar, the manifest, release notes and source revision/hash. A single direct build is never a release input. Upload sends the release notes as packaged (to fix them afterwards, use `gh release edit --notes-file`), re-checks them, the packaged bytes and the source hash
and refuses stale, missing or changed artifacts and published releases. Each downloaded copy of the firmware
and guides must match its SHA-256 in the original package record (`release.json`). An upload/download
failure leaves the release unpublished; rerun upload to repair the draft. Packaging needs no GitHub credentials. The first build and the third-party checks need network access.

## Refresh the web guide

The [web guide](https://diamondbond.github.io/q2-pod/guide/) uses the same [manual](manual/guide.html) as the downloadable editions. Publishing the firmware updates the downloads. The website publishes from `gh-pages`.

1. When the manual or its pictures change, run `python3 src/guide.py ../q2-pod` in the `gh-pages` checkout. Pass the path to the firmware checkout for this release.
2. [Preview the site](https://github.com/DiamondBond/q2-pod/blob/gh-pages/README.md#refresh-the-user-guide) and follow the Guide link from the landing page.
3. Publish the generated page and changed pictures with the website.

## Betas, and the release after them

A beta keeps the release's `VERSION` and so its tag. `upload --publish` refuses one (`BETA` is not 0), so a beta goes out by hand, and the flag matters: without `--prerelease` it becomes Latest, which Network Update offers to everyone.

```sh
python3 tools/release.py upload /tmp/q2-release
gh release edit 1.8.0 --draft=false --prerelease
```

Before the next beta, or the release itself, delete the published one together with its tag:

```sh
gh release delete 1.8.0 --yes --cleanup-tag
```

GitHub's web page deletes the release and leaves the tag, and GitHub then keeps that tag on the beta's commit whatever `--target` says. Upload refuses a tag that is on another commit than the packaged one, so a tag left behind stops it there. For the release itself set `BETA = 0`, package into a fresh directory and `upload --publish`.
