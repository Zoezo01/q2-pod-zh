#!/usr/bin/env python3
"""Give upstream's English-UI tests this fork's Chinese expectations at runtime.

Upstream asserts strings like b'Search' or 'Library'. The Chinese build says
搜索 and 音乐. test/i18n_zh.py holds the pairs; this module rewrites the literal
constants of test modules as they are imported, so no upstream assertion has to
be edited and a merge from upstream never conflicts over translations.

Two entry points:
  pytest        test/conftest.py calls install() (automatic, for test/unit and
                test/fw alike).
  a test script python3 test/zh_expect.py patch.py /tmp/q2-build
                (same arguments as running test/patch.py directly).

Set Q2_ZH_EXPECT=0 to run the suites with upstream's untouched assertions.
Only files under test/ are rewritten; tools/ and the shipped payload are never
touched. Pytest's assertion rewriting is re-applied to the rewritten AST, so
failing tests keep their usual diffs.
"""
from __future__ import annotations

import ast
import importlib.abc
import importlib.util
import os
import pathlib
import re
import sys

TEST_DIR = pathlib.Path(__file__).resolve().parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

from i18n_zh import ZH, ZH_BYTES, ZH_PATTERNS as _PATTERNS, ZH_FORMATS as _FORMATS, _fill  # noqa: E402
from i18n_zh import ZH_BY_MODULE, ZH_BY_TEST, ZH_SKIP_MODULES, ZH_SKIP_TESTS  # noqa: E402

# Our own infrastructure, plus the Chinese-only suite: rewriting them would
# change the mechanism itself and the one test that asserts Chinese directly.
INFRASTRUCTURE = {'i18n_zh', 'zh_expect', 'gen_zh_expect', 'chinese', 'conftest'}


def enabled() -> bool:
    return os.environ.get('Q2_ZH_EXPECT', '1') != '0'


_NAMES = re.compile(r'[A-Za-z_][A-Za-z0-9_]*(,\s*[A-Za-z_][A-Za-z0-9_]*)*\Z')


def _constants(node, module, own):
    """Walk a module, yielding each string constant with the words of its scope: the
    module's, or a function's own (ZH_BY_TEST). Skipped: whole functions on the
    exclusion list, and the names a parametrize gives its arguments ("slot, removed")."""
    skip = None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == 'parametrize' and node.args:
        skip = node.args[0]
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if (module, child.name) in ZH_SKIP_TESTS:
                continue
            yield from _constants(child, module, ZH_BY_TEST.get((module, child.name)) or own)
            continue
        if child is skip:
            continue
        if isinstance(child, ast.Constant):
            yield child, own
        yield from _constants(child, module, own)


_REF = re.compile(r'\\(\d+)')
# A sentence that happens to end as a message does ("the fork server stopped") is no
# message: a name carrying an article or a conjunction is prose.
_PROSE = re.compile(r'^(?:the|a|an)\s|\b(?:and|stayed|was|is)\b', re.I)


def _known(text):
    """A captured piece of a message: its own pair in the table ("Off" of "USB DAC Charging: %s");
    a name the table does not have ("Foo") stays as the message says it."""
    return ZH.get(text) or _by_pattern(text) or text


def _template(rep):
    return lambda m: _REF.sub(lambda r: _known(m.group(int(r.group(1)))), rep)


# Each pattern's replacement is a function, so a captured piece is translated too.
ZH_PATTERNS = [(pat, rep if callable(rep) else _template(rep)) for pat, rep in _PATTERNS]
ZH_FORMATS = [(pat, (lambda m, zh=zh: _fill(m, zh, _known))) for pat, zh in _FORMATS]


def _by_pattern(text):
    """A counted message's Chinese, by the hand-written patterns then the table's formats."""
    if _NAMES.fullmatch(text):
        return None  # a list of names ("slot, removed") fits a format; it is not one
    for pat, rep in ZH_PATTERNS + ZH_FORMATS:
        m = pat.match(text)
        if not m:
            continue
        if any(g and _PROSE.search(g) for g in m.groups()):
            continue
        return pat.sub(rep, text)  # sub, not rep(m): a trailing newline is the literal's too
    return None


def rewrite_tree(tree: ast.Module, module: str | None = None) -> ast.Module:
    """English literal -> the Chinese the build actually says (str and bytes)."""
    if not enabled() or module in ZH_SKIP_MODULES:
        return tree
    _words = {}
    for node, own in _constants(tree, module, ZH_BY_MODULE.get(module) or {}):
        value = node.value
        if id(own) not in _words:  # a scope's words: a skipped literal, a pair of its own
            _words[id(own)] = (set(own.get('skip', ())) | own.get('skip_bytes', set()),
                               own.get('pairs', {}), own.get('pairs_bytes', {}))
        skip, pairs, pairs_bytes = _words[id(own)]
        if isinstance(value, (str, bytes)) and value in skip:
            continue
        if isinstance(value, str):
            # an exact pair first; a counted message then maps by pattern, its numbers carried over
            new = pairs.get(value) or ZH.get(value) or _by_pattern(value)
        elif isinstance(value, bytes):
            # The firmware tests compare what the code wrote, in bytes, as often as in str.
            new = pairs_bytes.get(value) or ZH_BYTES.get(value)
            if new is None:
                try:
                    text = value.decode('utf-8')
                except UnicodeDecodeError:
                    continue
                new = _by_pattern(text)
                if new is not None:
                    new = new.encode('utf-8')
        else:
            continue
        if new is not None:
            node.value = new
    return tree


def compile_source(source: str, filename: str, module: str | None = None,
                   pytest_rewrite: bool = False):
    tree = rewrite_tree(ast.parse(source, filename=filename), module)
    if pytest_rewrite:
        # Keep upstream's rich assertion diffs. Our finder takes the place of
        # pytest's rewriting loader, so ask its transformer to run on our AST.
        try:
            from _pytest.assertion import rewrite
            rewrite.rewrite_asserts(tree, source.encode('utf-8'), filename, None)
        except (ImportError, AttributeError, TypeError):  # a pytest without this API
            pass
    return compile(tree, filename, 'exec', dont_inherit=True)


class _Loader(importlib.abc.Loader):
    def __init__(self, origin: str):
        self.origin = origin
        self.module = pathlib.Path(origin).stem

    def create_module(self, spec):
        return None

    def get_source(self, fullname):
        return pathlib.Path(self.origin).read_text(encoding='utf-8')

    def get_code(self, fullname):
        # Pytest injects '@pytest_ar' as an AST import alias, not a real module,
        # so the way to tell a pytest session is that pytest itself is loaded.
        # A standalone test script must not get rewritten asserts: there is no
        # assertion hook there to serve them.
        return compile_source(self.get_source(fullname), self.origin, self.module,
                              pytest_rewrite='pytest' in sys.modules)

    def exec_module(self, module):
        exec(self.get_code(module.__name__), module.__dict__)


class _Finder(importlib.abc.MetaPathFinder):
    """Take over imports of test/ modules, before pytest's own rewrite hook."""

    def find_spec(self, fullname, path=None, target=None):
        if not enabled() or fullname in _resolving:
            return None
        _resolving.add(fullname)
        try:
            spec = None
            for finder in sys.meta_path:
                if finder is self or isinstance(finder, _Finder):
                    continue
                # Pytest rewrites asserts in its own loader; ours does both.
                if finder.__class__.__name__ == 'AssertionRewritingHook':
                    continue
                find = getattr(finder, 'find_spec', None)
                if find is None:
                    continue
                try:
                    spec = find(fullname, path, target)
                except Exception:
                    continue
                if spec is not None:
                    break
        finally:
            _resolving.discard(fullname)
        if spec is None or not spec.origin or not spec.origin.endswith('.py'):
            return None
        origin = pathlib.Path(spec.origin).resolve()
        if TEST_DIR not in origin.parents or origin.stem in INFRASTRUCTURE:
            return None
        return importlib.util.spec_from_file_location(
            fullname, str(origin), loader=_Loader(str(origin)),
            submodule_search_locations=list(spec.submodule_search_locations or []))


_resolving: set[str] = set()


def install() -> None:
    if enabled() and not any(isinstance(f, _Finder) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder())


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip().splitlines()[7].strip(), file=sys.stderr)
        return 2
    install()
    script = TEST_DIR / argv[0]
    if not script.is_file():
        print(f'no such test script: {script}', file=sys.stderr)
        return 2
    sys.argv = [str(script), *argv[1:]]
    scope = {'__name__': '__main__', '__file__': str(script), '__package__': None,
             '__cached__': None, '__doc__': None, '__spec__': None}
    exec(compile_source(script.read_text(encoding='utf-8'), str(script),
                        module=script.stem), scope)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
