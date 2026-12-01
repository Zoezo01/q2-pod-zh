"""faults.py's shim against libc's own answers: what a test that has the firmware's allocations fail, or counts them,
relies on. Its calls are made here directly (the shim's __wrap_ names), as the firmware's reach it."""
import ctypes as C

import pytest

import faults
import host
from conftest import libc


@pytest.fixture(scope='module')
def library(library, tmp_path_factory):
    return faults.wrapped(library, tmp_path_factory.mktemp('faults'))


@pytest.fixture
def shim(fw):
    return (fw.fn('__wrap_calloc', C.c_void_p, C.c_size_t, C.c_size_t), fw.fn('__wrap_realloc', C.c_void_p, C.c_void_p, C.c_size_t),
            fw.fn('__wrap_strdup', C.c_void_p, C.c_char_p), fw.fn('__wrap_free', None, C.c_void_p))


def test_the_firmware_s_real_allocators_are_the_four_wrapped():
    """Of these libc calls that hand back memory to free, host.PURE (the real calls a patch makes) has the four wrapped
    alone: any other a patch calls is a stub a test answers."""
    allocators = {'malloc', 'calloc', 'realloc', 'reallocarray', 'free', 'strdup', 'strndup', 'wcsdup', 'asprintf',
                  'vasprintf', 'getline', 'getdelim', 'open_memstream', 'posix_memalign', 'aligned_alloc', 'memalign',
                  'valloc', 'realpath', 'canonicalize_file_name', 'getcwd', 'get_current_dir_name', 'scandir', 'tempnam'}
    assert host.PURE & allocators == set(faults.ALLOCATORS)


def test_unarmed_each_call_is_libc_s_and_counted_while_held(fw, shim):
    calloc, realloc, strdup, free = shim
    start = faults.held(fw)
    p = calloc(3, 5)
    assert p and C.string_at(p, 15) == bytes(15) and faults.held(fw) == start + 1  # zeroed, its size
    C.memmove(p, b'abcdefghijklmno', 15)
    q = realloc(p, 4000)
    assert q and C.string_at(q, 15) == b'abcdefghijklmno' and faults.held(fw) == start + 1  # moved or not, one block
    s = strdup(b'song')
    assert C.string_at(s) == b'song' and faults.held(fw) == start + 2
    n = realloc(None, 10)  # realloc(NULL) allocates
    assert n and faults.held(fw) == start + 3
    free(q), free(s), free(None)
    realloc(n, 0)  # libc frees the block a realloc to 0 is given
    assert faults.held(fw) == start and faults.failed(fw) == 0


def test_armed_only_what_a_test_names_fails_and_a_failed_realloc_keeps_its_block(fw, shim):
    calloc, realloc, strdup, free = shim
    failed = faults.failed(fw)
    faults.arm(fw, calloc_from=100)
    assert not calloc(1, 100) and not calloc(10, 10) and not calloc(1 << 62, 8)  # its size, a product, an overflow
    small = calloc(1, 99)
    assert small and faults.failed(fw) == failed + 3
    faults.arm(fw, realloc=2)  # a growth of a block the shim handed out
    C.memmove(small, b'kept', 5)
    assert not realloc(small, 4000) and C.string_at(small) == b'kept' and faults.failed(fw) == failed + 4
    small = realloc(small, 50)  # a shrink is no growth
    grown = realloc(libc.calloc(1, 8), 4000)  # nor is a block the shim never handed out refused
    fresh = realloc(None, 8)  # nor a new one
    assert small and C.string_at(small) == b'kept' and grown and fresh and faults.failed(fw) == failed + 4
    faults.arm(fw, realloc=1)
    freed = calloc(1, 8)
    assert not realloc(None, 8) and faults.failed(fw) == failed + 5
    held = faults.held(fw)
    realloc(freed, 0)  # a realloc to 0 is libc's free, which nothing fails
    assert faults.held(fw) == held - 1 and faults.failed(fw) == failed + 5
    faults.arm(fw, strdup_of=b'/m/b')
    a, b = strdup(b'/m/a'), strdup(b'/m/b')
    assert a and not b and faults.failed(fw) == failed + 6
    faults.arm(fw)
    again, page = strdup(b'/m/b'), calloc(1, 4096)
    assert again and C.string_at(again) == b'/m/b' and page and faults.failed(fw) == failed + 6
    for p in (small, grown, fresh, a, again, page):
        free(p)


def test_a_free_of_a_block_the_shim_never_handed_out_counts_nothing(fw, shim):
    free = shim[3]
    start = faults.held(fw)
    free(libc.calloc(1, 16))
    assert faults.held(fw) == start


def test_each_freed_block_leaves_its_room_whatever_address_comes_next(fw, shim):
    """More blocks than the shim's table has slots, each freed before the next is made (under ASan each at an address
    of its own): the table holds only what is held, and finds each block among the others."""
    calloc, free = shim[0], shim[3]
    start, kept = faults.held(fw), [calloc(1, 16) for _ in range(1000)]
    for _ in range(1 << 18):
        free(calloc(1, 16))
    for p in kept:
        free(p)
    assert faults.held(fw) == start
