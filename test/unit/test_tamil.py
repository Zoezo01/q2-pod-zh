"""The lyrics renderer and Language pack agree on the private-use cluster codes."""
import ctypes as C
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def tamil(tmp_path_factory):
    so = tmp_path_factory.mktemp('tamil') / 'tamil.so'
    subprocess.run(['clang', '-shared', '-fPIC', '-DPEQ_HOST', '-Wall', '-Wextra', '-Werror',
                    str(ROOT / 'patch/tamil.c'), '-o', str(so)], check=True)
    fn = C.CDLL(str(so)).tamil_cluster
    fn.argtypes = [C.POINTER(C.c_uint), C.c_uint, C.POINTER(C.c_uint)]
    fn.restype = C.c_uint
    return fn


@pytest.mark.parametrize('text, code, consumed', [
    ('A', ord('A'), 1), ('漢', ord('漢'), 1), ('ش', ord('ش'), 1), (' ', 32, 1),
    ('அ', 0xE850, 1), ('க', 0xE950, 1), ('கி', 0xE952, 2), ('கீ', 0xE953, 2),
    ('கு', 0xE954, 2), ('கூ', 0xE955, 2), ('கெ', 0xE956, 2), ('கே', 0xE957, 2),
    ('கை', 0xE958, 2), ('கொ', 0xE959, 2), ('கோ', 0xE95A, 2), ('கௌ', 0xE95B, 2),
    ('க்', 0xE95C, 2), ('கொ', 0xE959, 3), ('கோ', 0xE95A, 3), ('கௌ', 0xE95B, 3),
    ('ஔ', 0xE940, 2), ('ஔ', 0xE940, 1), ('க்ஷோ', 0xE7EA, 4),
    ('ஸ்ரீ', 0xE7F0, 4), ('ஶ்ரீ', 0xE7F1, 4), ('க் க', 0xE95C, 2),
])
def test_cluster(tamil, text, code, consumed):
    buf = (C.c_uint * len(text))(*map(ord, text))
    n = C.c_uint()
    assert tamil(buf, len(text), C.byref(n)) == code
    assert n.value == consumed
