# Diamond Sound Engine™ (DSE). Copyright (c) 2026 Diamond Bond
# SPDX-License-Identifier: GPL-3.0-only
#
# Additional terms under GPLv3 section 7(b) and 7(c): preserve this notice
# and the line below in this material and in the Appropriate Legal Notices
# displayed by works containing it. Mark changed versions as changed, and
# do not misrepresent their origin.
#
# "Contains the Diamond Sound Engine (DSE) by Diamond Bond,
# https://github.com/DiamondBond/libdse"
"""Shared input and output for the offline listening room fit."""
from hashlib import sha256
import struct

def checked(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f'Unexpected measurement: {path}')
    return data


def gain(db):
    return 10**(db/20)


def write(path, rate, h):
    # Four little-endian floats per frame in speaker-to-ear order LL, LR, RL, RR.
    data = h.astype('<f4').tobytes()
    header = struct.pack('<4sI8sIHHIIHH4sII4sI', b'RIFF', 48 + len(data), b'WAVEfmt ',
                         16, 3, 4, rate, 16*rate, 16, 32, b'fact', 4, len(h), b'data', len(data))
    path.write_bytes(header + data)
    checksum = 0
    for word, in struct.iter_unpack('<I', data):
        checksum = (33*checksum + word) & 0xffffffff
    return checksum
