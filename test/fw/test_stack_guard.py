"""patch/stack_guard.c in a host program: the guard's value from the kernel's own argument block, and a failed check."""
import pathlib
import signal
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAIN = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/auxv.h>
#include <unistd.h>
extern unsigned guard;
void fail(void);
int guarded_main(int argc, char **argv, char **envp);
int stock_main_trampoline(int argc, char **argv, char **envp) {
    unsigned char *random = (unsigned char *)getauxval(AT_RANDOM), *is = (unsigned char *)&guard;
    printf("%d %s %s %d\n", argc, argv[argc - 1], envp[0], !is[0] && !memcmp(is + 1, random + 1, 3));
    return 7;
}
int main(int argc, char **argv, char **envp) {
    if (!strcmp(argv[argc - 1], "fail")) fail();
    if (!strcmp(argv[argc - 1], "setenv")) setenv("LATE", "1", 1), envp = environ;
    return guarded_main(argc, argv, envp);
}
'''


@pytest.fixture(scope='module')
def program(tmp_path_factory):
    out = tmp_path_factory.mktemp('guard')
    (out/'main.c').write_text(MAIN)
    subprocess.run(['cc', '-O2', '-Wall', '-D_GNU_SOURCE', '-DPEQ_HOST', '-D__stack_chk_guard=guard', '-D__stack_chk_fail=fail', '-fno-stack-protector',
                    '-I', str(ROOT/'patch'), str(out/'main.c'), str(ROOT/'patch/stack_guard.c'), '-o', str(out/'program')], check=True)
    return out/'program'


@pytest.mark.parametrize('args', [['x'], ['a', 'b', 'x'], ['setenv']])
@pytest.mark.parametrize('env', [{'A': '1'}, {'A': '1', 'B': '', 'C': '3'}])
def test_the_guard_is_the_process_s_random_bytes_after_a_nul_and_main_runs_as_before(program, args, env):
    ran = subprocess.run([program, *args], env=env, capture_output=True, text=True)
    assert (ran.returncode, ran.stdout) == (7, f'{len(args) + 1} {args[-1]} A=1 1\n')


def test_without_an_environment_the_random_bytes_are_found_too(program):
    ran = subprocess.run([program, 'x'], env={}, capture_output=True, text=True)
    assert (ran.returncode, ran.stdout) == (7, '2 x (null) 1\n')


def test_a_failed_check_ends_the_program_by_a_signal(program):
    assert subprocess.run([program, 'fail']).returncode in (-signal.SIGILL, -signal.SIGTRAP)
