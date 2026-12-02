"""The firmware's own calloc, realloc, strdup and free through a shim, for a test that has one of them fail or counts what
the firmware still holds: fw.so relinked from its own objects with ld --wrap, as peak.py does, so Python's,
pytest's and libc's own allocations never reach it. Of libc's calls that hand back memory to free (test_faults.py
lists them), these four are the ones host.PURE lets the firmware make; any other libc call is a stub a test answers.

A test class opts in by overriding conftest's library, and every fixture built on fw then loads the shim's:

    class TestNoRoom:
        @pytest.fixture(scope='class')
        @classmethod
        def library(cls, library, tmp_path_factory):
            return faults.wrapped(library, tmp_path_factory.mktemp('faults'))

Each of the shim's switches at 0 is libc's own answer. Each test's load of the library is its own copy (host.Fw), so
its counts start from nothing; a test still reads them as differences from where it starts. A test names the call
that fails, or the blocks a step leaves held, as the firmware makes them today: firmware that allocates otherwise
changes the test. The counts see the firmware's frees, not stock's of a block handed to it (none is today)."""
import ctypes as C
import pathlib
import subprocess

import host

HERE = pathlib.Path(__file__).resolve().parent

ALLOCATORS = ('calloc', 'realloc', 'strdup', 'free')


def wrapped(library, out):
    """library relinked with peak_shim.c in front of the firmware's allocators, beside the files host.build left with it (a
    fixture reads an object there): under test/cmut/run.py its mutant's object, under its coverage pass gcov's, whose
    counts this library writes as the other does. Linked as host.build links, its objects in the same order; every
    symbol library defines is defined alike, and only the shim's beside them, or it raises."""
    for path in library.parent.iterdir():
        if path.name != 'fw.so':
            (out/path.name).symlink_to(path.resolve())
    shim = out/'shim'
    shim.mkdir()
    subprocess.run(['cc', '-O1', '-fPIC', '-c', str(HERE/'peak_shim.c'), '-o', str(shim/'shim.o')], check=True)
    wrap = ','.join(f'--wrap={name}' for name in ALLOCATORS)
    objects = [out/(source.stem + '.o') for source in host.SOURCES] + [out/'fw_stubs.o']
    subprocess.run(['cc', '-shared', *host.flags(), '--coverage', *map(str, objects), str(shim/'shim.o'), '-lm',
                    f'-Wl,{wrap}', '-o', str(out/'fw.so')], check=True)
    symbols = lambda path: {(r[-1], r[2], r[1]) for r in host.nm(path, '-S', '--defined-only') if len(r) == 4}
    had, has = symbols(library), symbols(out/'fw.so')
    if not had <= has or {s[0] for s in has - had} - {s[0] for s in symbols(shim/'shim.o')}:
        raise RuntimeError(f'{out/"fw.so"} is not {library} with the shim beside it')
    return out/'fw.so'


def arm(fw, calloc_from=0, realloc=0, strdup_of=b''):
    """What fails from now: a calloc of calloc_from bytes or more; with realloc 1 every realloc, with 2 one that grows a
    block the shim handed out; a strdup of exactly strdup_of. Nothing, as called with none."""
    fw.var('q2f_calloc_from', C.c_ulong).value = calloc_from
    fw.var('q2f_realloc', C.c_int).value = realloc
    fw.var('q2f_strdup_of', C.c_char * 4096).value = strdup_of


def held(fw):
    """The firmware's blocks the shim handed out and nothing has freed."""
    return fw.var('q2f_held', C.c_long).value


def failed(fw):
    """The calls the shim has failed."""
    return fw.var('q2f_failed', C.c_long).value
