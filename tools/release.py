#!/usr/bin/env python3
"""Package the release locally; optionally upload and publish it, verified."""
import argparse
import concurrent.futures
import hashlib
import importlib.util
import itertools
import json
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
from build import ROOT, REPO, VERSION, BETA, TAG, ZIP_SHA, DEMO_SHA, build, check, need, run, source_sha256, version_ok
from thirdparty import sha256

# Network Update (patch/netupdate.c) finds the asset of this name in the release, for its size and
# digest, and fetches releases/download/<tag>/<ASSET>, so the name can't carry the version.
ASSET = 'update.tar'
# Rebuilt from docs/manual every release, for a release of their own, tagged GUIDE_TAG, which the README links.
GUIDES = ['Q2-Pod-User-Guide.pdf', 'Q2-Pod-User-Guide.epub', 'Q2-Pod-User-Guide.md']
GUIDE_TAG = 'guide'


def notes():
    """This version's entry from docs/changelog.md, so a release edits only VERSION (BETA for a pre-release) and the changelog:
    its bold version heading, then one bullet a sentence, or its nested bullets as written."""
    prefix = f'- **{VERSION}**'  # entries up to V1.0 read **V1.0**, up to V7.6 **V7.6R / V7.6I**
    lines = (ROOT/'docs/changelog.md').read_text().splitlines()
    i = need(next((i for i, l in enumerate(lines) if l.startswith(prefix)), None), f'docs/changelog.md has no {prefix} entry')
    check(not any(l.startswith('- **') for l in lines[:i]), f"{VERSION} is not docs/changelog.md's newest entry")
    title, text = lines[i][2:].split(':', 1)
    if not text.strip():  # a nested entry: its indented bullets, one level out
        return '\n'.join([title, *(l[2:] for l in itertools.takewhile(lambda l: l.startswith('  '), lines[i+1:]))])
    return '\n'.join([title, *('- '+s for s in re.split(r'(?<=[.!?]) +(?=[A-Z*"]|iPod)', text.strip()))])


def release_body(text, assets):
    """The version heading and its bullets (notes()) plus the SHA-256 block used by previous releases."""
    return '\n'.join([text, '', 'SHA-256:', f'- {ASSET} ({TAG}): `{assets[ASSET]}`']) + '\n'


def validate(directory):
    m = json.loads((directory/'manifest.json').read_text())
    check(m['version'] == TAG, 'Wrong build identity')
    check(m['update_repo'] == REPO, f"Network Update fetches {m['update_repo']}'s releases, not {REPO}'s")
    check(m.get('lastfm_app'), "No Q2 Pod Last.fm pair built in: ~/.config/q2-pod/lastfm.ini needs API_KEY and API_SECRET")
    check(m['input_zip_sha256'] == ZIP_SHA and m['stock_demo_sha256'] == DEMO_SHA, 'Wrong stock identity')
    # test/patch.py (below) checks the sources and the demo, stock-demo and patch.bin hashes.
    for name, key in [('rootfs.squashfs', 'rootfs_sha256'), ('update.tar', 'update_sha256')]:
        check(sha256(directory/name) == m[key], f'{directory/name}: hash mismatch')
    with tarfile.open(directory/'update.tar') as t:
        check(t.getnames() == ['firmware_v20.info', 'recovery-update', 'recovery-update/xImage',
                               'recovery-update/rootfs.squashfs'], 'Unexpected update members')
        info = need(t.extractfile('firmware_v20.info'), 'Unreadable firmware_v20.info').read().decode().splitlines()
        check(info[:2] == ['Shanling Q2', TAG] and len(info) == 4, 'Wrong update identity')
        for line, name, key in zip(info[2:], ['recovery-update/xImage', 'recovery-update/rootfs.squashfs'],
                                  ['kernel_sha256', 'rootfs_sha256']):
            md5, digest = hashlib.md5(), hashlib.sha256()
            with need(t.extractfile(name), f'Unreadable {name}') as payload:
                while block := payload.read(1 << 20):
                    md5.update(block)
                    digest.update(block)
            check(line.split() == [md5.hexdigest(), name] and digest.hexdigest() == m[key], 'Update payload mismatch')
    suites(directory)
    return {key: m[key] for key in ('payload_room', 'state_room', 'rootfs_room')}


def suites(directory):
    """Each suite reads the build in a separate process. Bound the number of live emulators
    and report every failure in catalogue order, regardless of completion order."""
    tests = (('peq',), ('build', '--build', directory), ('patch', directory),
             ('playback', directory), ('m4b', directory), ('ldac', directory),
             ('id3', directory), ('taglib_id3', directory), ('headset_io', directory), ('bluealsa', directory),
             ('dlna_library', directory),
             ('coverflow',), ('mp3',), ('mp3_gapless',),
             ('mp3_gapless_player', directory), ('player_seam', directory), ('bt_resample', directory),
             ('xfade_player', directory), ('hci_natural', directory),
             ('hci_ao', directory), ('hci_wait', directory), ('hci_http', directory),
             ('remote',), ('thirdparty', directory))
    def run_suite(entry):
        test, *args = entry
        return subprocess.call([sys.executable, ROOT/f'test/{test}.py', *map(str, args)])
    with concurrent.futures.ThreadPoolExecutor(int(os.getenv('Q2_JOBS', '4'))) as pool:
        failed = [f'test/{entry[0]}.py' for entry, status in zip(tests, pool.map(run_suite, tests)) if status]
    check(not failed, f'Failed: {", ".join(failed)}')


def compare_update(first, second, message, dest=None):
    """Compare both archives byte for byte, hashing and optionally copying the same blocks."""
    digest = hashlib.sha256()
    with first.open('rb') as a, second.open('rb') as b:
        while block := a.read(1 << 20):
            check(block == b.read(len(block)), message)
            digest.update(block)
            if dest is not None: dest.write(block)
        check(not b.read(1), message)
        return a.tell(), digest.hexdigest()


def package(stock, out):
    check(version_ok(VERSION, BETA), f'VERSION must be three single digits (x.y.z) and BETA 0-9: {VERSION}, {BETA}')
    check(not out.exists(), 'Release output must be a fresh directory')
    text = notes()  # its changelog entry is the newest, before anything is built
    check(not run('git', '-C', ROOT, 'status', '--porcelain', '--', 'patch', 'tools', 'assets', 'docs', 'test', 'LICENSE', 'requirements.txt').strip(),
          'Commit the build inputs before packaging')
    out.mkdir(parents=True)
    source = source_sha256()
    revision = run('git', '-C', ROOT, 'rev-parse', 'HEAD').strip()
    for suffix in ('', '-repeat'):
        build(stock, out/('build'+suffix), ROOT/'assets/boot-logo.jpg')
    # The byte comparison below proves the repeat build; validate the first only.
    room = validate(out/'build')
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        staged = pathlib.Path(tmp)/ASSET
        with staged.open('wb') as dest:
            _, digest = compare_update(out/'build/update.tar', out/'build-repeat/update.tar', 'Non-reproducible update', dest)
        staged.replace(out/ASSET)
    checksums = {ASSET: digest}
    subprocess.run([sys.executable, str(ROOT/'docs/manual/build.py'), str(out/GUIDES[0])], check=True)
    check(source == source_sha256() and revision == run('git', '-C', ROOT, 'rev-parse', 'HEAD').strip(),
          'Source changed during release build')
    (out/'release-notes.md').write_text(release_body(text, checksums))
    record = dict(tag=VERSION, revision=revision, source_sha256=source, assets=checksums, **room,
                  guide={name: sha256(out/name) for name in GUIDES},
                  notes_sha256=sha256(out/'release-notes.md'))
    (out/'release.json').write_text(json.dumps(record, indent=2)+'\n')
    print(f'Validated and reproducible: {out}')


def landed(gh, tag, expected, out):
    """Check the downloads against the packaged hashes, even if the local files changed during upload."""
    run(*gh, 'upload', tag, *(out/name for name in expected), '--clobber')
    with tempfile.TemporaryDirectory(prefix='q2-release-verify-') as tmp:
        run(*gh, 'download', tag, '--dir', tmp)
        for name, digest in expected.items():
            check(sha256(pathlib.Path(tmp)/name) == digest, f'Remote asset mismatch: {name}')


def upload(out, publish=False):
    check(not (publish and BETA), 'A beta is a pre-release: set BETA = 0 in tools/build.py to publish')
    record = json.loads((out/'release.json').read_text())
    check(record['tag'] == VERSION and record['source_sha256'] == source_sha256(), 'Wrong release source/tag')
    check(set(record['assets']) == {ASSET}, f'The release is {ASSET} alone')
    # package() validated this tree; the update bytes and source hash prove it is unchanged.
    size, digest = compare_update(out/ASSET, out/'build/update.tar', 'Release update mismatch')
    check(digest == record['assets'][ASSET], 'Release update mismatch')
    check(record.get('guide') == {name: sha256(out/name) for name in GUIDES}, 'User guide mismatch')
    # The notes packaged from the changelog then, which the source hash doesn't cover.
    check(sha256(out/'release-notes.md') == record.get('notes_sha256'),
          'Release notes mismatch, or release.json is from an older package: package again')
    gh = ['gh', '--repo', REPO, 'release']
    # Listing distinguishes an absent tag from an authentication/network failure.
    releases = json.loads(run(*gh, 'list', '--limit', '1000', '--json', 'tagName,isDraft'))
    existing = next((r for r in releases if r['tagName'] == VERSION), None)
    if existing:
        check(existing['isDraft'], 'Refusing to overwrite a published release')
    # GitHub leaves an existing tag where it is and ignores --target, so a tag a deleted pre-release left behind
    # would put this release on that commit. The last line is an annotated tag's commit.
    tag = run('git', 'ls-remote', f'https://github.com/{REPO}.git', f'refs/tags/{VERSION}', f'refs/tags/{VERSION}^{{}}').split()
    check(not tag or tag[-2] == record['revision'],
          f'Tag {VERSION} is on another commit: gh release delete {VERSION} --cleanup-tag, or delete the tag')
    run(*gh, 'edit' if existing else 'create', VERSION, '--draft', '--target', record['revision'], '--title', VERSION,
        '--notes-file', out/'release-notes.md')
    landed(gh, VERSION, record['assets'], out)
    # Network Update installs from GitHub's own record of update.tar: its size and its digest.
    assets = json.loads(run(*gh, 'view', VERSION, '--json', 'assets'))['assets']
    tar = next((a for a in assets if a['name'] == ASSET), {})
    check(tar.get('size') == size and tar.get('digest') == f'sha256:{digest}',
          f"GitHub's record of {ASSET} has no matching size and digest: Network Update would refuse it")
    if publish:
        # The guide's own release, a pre-release so it is never Latest, which Network Update offers.
        if not any(r['tagName'] == GUIDE_TAG for r in releases):
            run(*gh, 'create', GUIDE_TAG, '--prerelease', '--latest=false', '--title', 'User Guide', '--notes',
                'The Q2 Pod user guide for the latest release, as PDF, EPUB and Markdown.\n\n'
                f'To install or update Q2 Pod, get update.tar from the [latest release](https://github.com/{REPO}/releases/latest).')
        landed(gh, GUIDE_TAG, record['guide'], out)
        run(*gh, 'edit', VERSION, '--draft=false')
    print(f'{"Published" if publish else "Verified draft"}: https://github.com/{REPO}/releases/tag/{VERSION}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest='command', required=True)
    p = commands.add_parser('package')
    p.add_argument('zip', type=pathlib.Path)
    p.add_argument('--out', type=pathlib.Path, required=True)
    p = commands.add_parser('upload')
    p.add_argument('out', type=pathlib.Path)
    p.add_argument('--publish', action='store_true')
    a = ap.parse_args()
    try:
        if a.command == 'package':
            # Validation runs the MIPS suite, so fail before two builds, not after them.
            check(importlib.util.find_spec('unicorn') is not None,
                  'Release validation needs the requirements.txt environment: pip install -r requirements.txt')
            package(a.zip, a.out.resolve())
        else:
            upload(a.out.resolve(), publish=a.publish)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        ap.error(str(exc))
