#!/usr/bin/env python3
"""Check an ordinary card app's release ZIP locally, without extracting or running it."""
import argparse
import lzma
import re
import stat
import zipfile
import zlib

# CARD_RESERVED in patch/peq.h, and the two special ids in patch/netupdate.c.
RESERVED = {'coverflow', 'downpic', 'q2', 'sldp', 'tidal', 'art-file', 'bt', 'log', 'player', 'playing', 'scan-file',
            'rockbox', 'themes'}
PERSONAL = {'userdata', 'settings', 'login', 'credentials', 'token', 'tokens'}


def check(repo, path, keep=()):
    """Return the privilege flags the author should disclose. Paths in keep are relative to .<id>/."""
    app = repo.removeprefix('q2-')
    if not re.fullmatch('[a-z0-9-]{1,15}', app) or app in RESERVED:
        raise ValueError(f'{repo}: invalid or reserved app id')
    folder = '.' + app
    protected = [p.rstrip('/').casefold() for p in keep]
    for p in protected:
        if not p or p.startswith(folder + '/') or '\\' in p or set(p.split('/')) & {'', '.', '..'}:
            raise ValueError(f'--keep needs a path relative to {folder}/')
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 1 << 30:
            raise ValueError('ZIP exceeds 1 GiB unpacked')
        seen = set()
        for entry in z.infolist():
            name = entry.filename
            parts = name.removesuffix('/').split('/')
            if (parts[0] != folder or set(parts) & {'', '.', '..'} or any(p.endswith((' ', '.')) for p in parts)
                    or re.search(r'[\\\x00-\x1f]', entry.orig_filename)
                    or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                raise ValueError(f'Expected regular files under {folder}/, found {name!r}')
            if re.search(r'["*:<>?|]', name) or any(len(p.encode('utf-16-le')) > 510 for p in parts):
                raise ValueError(f'A FAT32 or exFAT card cannot store the name {name!r}')
            rel = '/'.join(parts[1:]).casefold()
            if rel in seen:
                raise ValueError(f'Duplicate path on the card: {name}')
            seen.add(rel)
            if (rel.lstrip('.').split('/')[0].split('.')[0] in PERSONAL
                    or any(rel == p or rel.startswith(p + '/') for p in protected)):
                raise ValueError(f'Omit personal data from the ZIP: {name}')
        def required(name):
            item = f'{folder}/{name}'
            if item not in z.namelist() or not z.getinfo(item).file_size:
                raise ValueError(f'Missing or empty {item}')
        try:
            damaged = z.testzip()  # every entry, as the installer's unzip reads it
        except (OSError, EOFError, RuntimeError, lzma.LZMAError, zlib.error) as error:
            raise ValueError(f'Cannot unpack the ZIP: {error}') from error
        if damaged:
            raise ValueError(f'Damaged in the ZIP: {damaged}')
        required(f'q2-{app}')
        required('q2app')
        if z.getinfo(f'{folder}/q2app').file_size > 510:
            raise ValueError('q2app exceeds the 510 bytes read by the player')
        text = z.read(f'{folder}/q2app').decode('utf-8')
        flags = set()
        for line in text.split('\n'):
            key, _, value = line.rstrip('\r').partition('=')
            if key in ('root', 'takeover', 'game', 'lang', 'relocatable'):
                if value not in ('0', '1'):
                    raise ValueError(f'Use 0 or 1 for {key}')
                if value == '1':
                    flags.add(key)
        if not flags.intersection({'game', 'takeover', 'lang'}):
            required('run')
        return sorted(flags & {'root', 'takeover'})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', help='repository name, e.g. q2-example')
    parser.add_argument('zip')
    parser.add_argument('--keep', action='append', default=[], help='personal file or folder relative to .<id>/ (repeatable)')
    args = parser.parse_args()
    try:
        privileges = check(args.repo, args.zip, args.keep)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
        parser.error(str(error))
    print('Package layout OK')
    for flag in privileges:
        print(f'Disclose {flag}=1 in the listing and explain why the app needs root.')
