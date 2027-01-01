/* The stack guard of a payload (docs/internals.md, "Stack guard"). A function clang guards keeps a
 * copy of
 * __stack_chk_guard past its arrays and compares it before it returns, so a write past an array
 * ends the program instead of returning through what was written. */
#include "peq.h"

extern unsigned __stack_chk_guard;
unsigned __stack_chk_guard;

void __stack_chk_fail(void) __attribute__((noreturn));
void __stack_chk_fail(void) { __builtin_trap(); }

int stock_main_trampoline(int argc, char **argv, char **envp); /* the program's own main */
int guarded_main(int argc, char **argv, char **envp);

/* In main's place, so before the program has another thread or a guarded function has run. The
 * value is made as ld.so makes the libraries' own: the kernel's random bytes for this process, the
 * first of them a NUL, which no copied string gets past. */
int guarded_main(int argc, char **argv, char **envp) {
    unsigned long *aux = (unsigned long *)(argv + argc + 1); /* not envp: a setenv moves that */
    while (*aux++) {}
    for (; *aux; aux += 2)
        if (*aux == 25) /* AT_RANDOM */
            memcpy(&__stack_chk_guard, (void *)aux[1], sizeof __stack_chk_guard);
    __stack_chk_guard &= ~0xffu;
    return stock_main_trampoline(argc, argv, envp);
}
