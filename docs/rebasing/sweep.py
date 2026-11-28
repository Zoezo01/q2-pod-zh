"""Literals a rebase left as they were on main, for hand review: sweep.py MODE REPO ..., MODE one of mem, word, same
and gp below (sweep.py alone lists them). Every mode walks REPO's tracked files against main's copy (same's BASE)."""
import sys, re, pathlib, subprocess
R = ['zero','at','v0','v1','a0','a1','a2','a3','t0','t1','t2','t3','t4','t5','t6','t7','s0','s1','s2','s3','s4','s5','s6','s7','t8','t9','k0','k1','gp','sp','fp','ra']
OPS = {0x20: 'lb', 0x21: 'lh', 0x23: 'lw', 0x24: 'lbu', 0x25: 'lhu', 0x28: 'sb', 0x29: 'sh', 0x2b: 'sw', 0x31: 'lwc1', 0x35: 'ldc1', 0x39: 'swc1', 0x3d: 'sdc1'}
HEX = re.compile(r'(?<![0-9A-Za-z_])0[xX]([0-9a-fA-F]{6,7})(?=(?:[uU][lL]{0,2})?(?![0-9A-Za-z_]))')
def s16(x): return x - 0x10000 if x & 0x8000 else x
def walk(repo, paths, ends=None, base='main'):
    """(path, text, base's text) for each tracked file under paths that reads as UTF-8, ending in one of ends if given."""
    for rel in subprocess.check_output(['git', '-C', repo, 'ls-files', '--', *paths], text=True).split():
        if ends and not rel.endswith(ends): continue
        try: now = (pathlib.Path(repo)/rel).read_text()
        except (UnicodeDecodeError, FileNotFoundError): continue
        yield rel, now, subprocess.run(['git', '-C', repo, 'show', f'{base}:{rel}'], capture_output=True, text=True).stdout
def mem(repo):
    """Load/store instruction-word literals in tools/ and patch/ipod.json, unchanged from main, off a base that is not the
    stack, the frame or gp, with an offset too large for a struct field (>= 0x200 or negative): the low half of a stock data
    address that the rebase cannot see inside a replacement word. sweep.py mem REPO"""
    for rel, new, old in walk(repo, ['tools', 'patch/ipod.json', 'patch'], ('.py', '.json', '.c', '.h', '.inc', '.S')):
        if rel.endswith('rebase.py'): continue
        old = old.lower()
        for i, line in enumerate(new.splitlines(), 1):
            for m in re.finditer(r'0x([0-9a-f]{8})\b', line, re.I):
                w = int(m.group(1), 16); op, rs, rt, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, s16(w & 0xffff)
                if op in OPS and rs not in (28, 29, 30, 0) and (imm < 0 or imm >= 0x200) and m.group(0).lower() in old:
                    print(f'{rel}:{i}: {m.group(0)} {OPS[op]} ${rt},{imm:#x}(${rs})   | {line.strip()[:130]}')
def kind(w):
    op, rs, rt, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xffff
    if op == 9 and rs not in (0, 28, 29) and (rs != rt or rs == 25): return f'addiu ${R[rt]},${R[rs]},{s16(imm):#x}'
    if op in (4, 5, 6, 7): return f'b{["eq","ne","lez","gtz"][op-4]} ${R[rs]},${R[rt]},{s16(imm)*4+4:+#x}'
    if op == 1 and rt in (0, 1, 0x10, 0x11): return f'{["bltz","bgez","","","","","","","","","","","","","","","bltzal","bal/bgezal"][rt]} ${R[rs]},{s16(imm)*4+4:+#x}'
    if op in (2, 3): return f'{"j" if op == 2 else "jal"} {(w & 0x3ffffff) << 2:#x}'
    if op == 0xf: return f'lui ${R[rt]},{imm:#x}'
    return None
def word(repo):
    """Instruction-word literals in tools/ and patch/ipod.json whose value also exists in main's copy of the file and that are
    position-dependent: addiu off a non-stack base, branches, bal, j/jal. sweep.py word REPO"""
    for rel, new, old in walk(repo, ['tools', 'patch/ipod.json'], ('.py', '.json')):
        if rel.endswith('rebase.py'): continue
        old = old.lower()
        for i, line in enumerate(new.splitlines(), 1):
            for m in re.finditer(r'0x([0-9a-f]{8})\b', line, re.I):
                w = int(m.group(1), 16); k = kind(w)
                if k and m.group(0).lower() in old: print(f'{rel}:{i}: {m.group(0)} {k}   | {line.strip()[:120]}')
def same(repo, base='main'):
    """Hex literals in the stock executables' address range that a file has on main and on the branch alike:
    sweep.py same REPO [BASE=main]. The rebase tool rewrites only what it judges an address; this lists what it left."""
    for rel, now, old in walk(repo, ['patch', 'tools', 'test', 'docs'], base=base):
        olds = {int(m[1], 16) for m in HEX.finditer(old)}
        for n, line in enumerate(now.split('\n'), 1):
            for m in HEX.finditer(line):
                v = int(m[1], 16)
                if 0x400000 <= v < 0xb30000 and v in olds:
                    print(f'{rel}:{n}: {m[0]} | {line.strip()[:150]}')
def slot(e, w):
    a = e.gp + s16(w & 0xffff)
    lo, size = e.sec['.got'][0], e.sec['.got'][2]
    if not lo <= a < lo + size: return None
    return e.got.get(a) or e.where(e.u32(a))
def gp(repo, ra, rb):
    """gp-relative load literals (lw REG, OFF($gp)) in our sources that the rebase left as they were in main, and whose GOT
    slot names a different thing in the new stock: sweep.py gp REPO OLD_ROOT NEW_ROOT"""
    sys.path.insert(0, repo + '/tools')
    import rebase
    A = rebase.Elf((pathlib.Path(ra)/'release/bin/demo').read_bytes())
    B = rebase.Elf((pathlib.Path(rb)/'release/bin/demo').read_bytes())
    for rel, new, old in walk(repo, ['tools', 'patch', 'test', 'docs'], ('.py', '.json', '.c', '.h', '.inc', '.S', '.md')):
        old = old.splitlines(); oldset = set(old); oldtext = '\n'.join(old).lower()
        for i, line in enumerate(new.splitlines(), 1):
            for m in re.finditer(r'0x(8f[89][0-9a-f]{5})\b', line, re.I):
                w = int(m.group(1), 16)
                if (w >> 21) & 31 != 28: continue
                sa, sb = slot(A, w), slot(B, w)
                mark = 'UNCHANGED-LINE' if line in oldset else 'IN-MAIN-TOO' if m.group(0).lower() in oldtext else 'new-value'
                if sa != sb or sb is None:
                    print(f'{rel}:{i}: {m.group(0)} {mark}  old slot={sa}  new slot={sb}')
MODES = {'mem': mem, 'word': word, 'same': same, 'gp': gp}
if len(sys.argv) < 3 or sys.argv[1] not in MODES: sys.exit(__doc__ + ''.join(f'\n\n{k}: {f.__doc__}' for k, f in MODES.items()))
MODES[sys.argv[1]](*sys.argv[2:])
