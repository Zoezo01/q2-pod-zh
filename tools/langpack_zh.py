#!/usr/bin/env python3
"""中文版的语言包：拿上游 q2-langs 的 langs.zip 换个壳，把我们自己的中文表 lang/zh_CN.tsv 换进去。

    python3 tools/langpack_zh.py build --upstream langs.zip [--out dist-zh]
    python3 tools/langpack_zh.py check --upstream langs.zip

为什么这么做（docs/changelog-zh.md 1.9.9 之后的新线）：
- 中文不再编进固件。固件是上游英文原样，加上几个自己的功能补丁；语言包是卡带应用，内容与
  q2-langs 同格式（q2app 说 lang=1，lang/<code>.tsv 三列：key、English、译文）。
- 语言包和固件发在同一个仓库的同一个 Release 里：update.tar 是固件，langs-zh-<版本>.zip 是语言包。
  应用商店对每个清单仓库取最新 Release 的第一个 .zip，所以不用另建仓库。
- 壳要跟固件对 repo 名的推导一致（patch/netupdate.c 的 shelf_app）：repo Zoezo01/q2-pod-zh →
  id "pod-zh" → 卡上目录 .pod-zh/、二进制 .pod-zh/q2-pod-zh（上游是 .langs/ 与空的 .langs/q2-langs
  标记文件）。清单 sources.list 的 [Languages] 下写的是 Zoezo01/q2-pod-zh。
- 版本：LANGPACK_VERSION 写进资产名 langs-zh-<版本>.zip。固件 patch/netupdate.c 的 langpack_ver()
  从资产名读它，安装后记进 .q2/apps/pod-zh.tag；固件 Release 的 tag 怎么变都不影响语言包，
  只有这里的版本 +1（改了译文/字体/表）才会在商店提示更新。
- .q2/apps/pod-zh.tag 也放进 zip：手动解压到卡根（不经过商店）时，商店同样认得已安装的版本。
  商店安装只搬 .pod-zh/ 下的文件，这个条目留在 staging 被清掉，.tag 由固件写，两者一致。
"""
import argparse
import hashlib
import io
import pathlib
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANGPACK_VERSION = 2  # +1 whenever lang/zh_CN.tsv, the shell or the fonts change: shown in the asset's name
ASSET = f'langs-zh-{LANGPACK_VERSION}.zip'
OLD_ROOT = '.langs/'  # q2-langs' folder on the card
ROOT_DIR = '.pod-zh/'  # ours: repo q2-pod-zh -> id pod-zh -> .<id>/
ZH = ROOT / 'lang' / 'zh_CN.tsv'
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def entries(upstream, zh=None):
    """(name, bytes) pairs for our pack, from the upstream langs.zip bytes and our zh_CN.tsv bytes."""
    # Windows 的工作树可能把换行转成 CRLF：表的内容一律按 LF 进包（和服务器构建出来的一致）
    zh = ZH.read_bytes().replace(b'\r\n', b'\n') if zh is None else zh
    if not zh.startswith(b'# '):
        raise ValueError(f'{ZH}: a table starts with "# " and the language name')
    out = []
    with zipfile.ZipFile(io.BytesIO(upstream)) as z:
        for i in z.infolist():
            if i.is_dir() or not i.filename.startswith(OLD_ROOT):
                continue
            rest = i.filename[len(OLD_ROOT):]
            name = ROOT_DIR + rest
            if rest == 'q2-langs':
                name = ROOT_DIR + 'q2-pod-zh'  # the empty marker binary, named after the app's id
            # 中文版只要简体中文一张表：上游 langs.zip 里其余三十多种语言的 .tsv 不进我们的包，
            # 系统设置的语言页就只列 English 与 简体中文（字体与许可文件仍留着）
            if rest.startswith('lang/') and rest.endswith('.tsv') and rest != 'lang/zh_CN.tsv':
                continue
            data = z.read(i)
            if rest == 'lang/zh_CN.tsv':
                data = zh
            out.append((name, data))
    out.append(('.q2/apps/pod-zh.tag', str(LANGPACK_VERSION).encode()))
    out.sort(key=lambda e: e[0])
    return out


def pack(items):
    """A deterministic zip: fixed date, sorted entries, deflate, 0644."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in items:
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.external_attr, info.compress_type = 0o100644 << 16, zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return buf.getvalue()


def verify(data):
    """Problems with a built pack (empty list when it is right): shell, q2app, our table, the tag."""
    bad = []
    need = {ROOT_DIR + 'q2app', ROOT_DIR + 'q2-pod-zh', ROOT_DIR + 'lang/zh_CN.tsv',
            '.q2/apps/pod-zh.tag'}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        for n in sorted(need - names):
            bad.append(f'missing {n}')
        for n in names:
            if n.startswith(OLD_ROOT):
                bad.append(f'upstream folder left: {n}')
            if n.startswith('/') or '/../' in n:
                bad.append(f'unsafe name: {n}')
        if ROOT_DIR + 'q2app' in names and b'lang=1' not in z.read(ROOT_DIR + 'q2app'):
            bad.append('q2app does not say lang=1')
        if ROOT_DIR + 'lang/zh_CN.tsv' in names and z.read(ROOT_DIR + 'lang/zh_CN.tsv') != ZH.read_bytes().replace(b'\r\n', b'\n'):
            bad.append('zh_CN.tsv is not lang/zh_CN.tsv')
        if '.q2/apps/pod-zh.tag' in names and z.read('.q2/apps/pod-zh.tag') != str(LANGPACK_VERSION).encode():
            bad.append('pod-zh.tag is not the version')
    return bad


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('build', 'check'):
        p = sub.add_parser(name)
        p.add_argument('--upstream', required=True, type=pathlib.Path,
                       help="q2-langs' langs.zip (https://github.com/DiamondBond/q2-langs/releases/latest)")
        if name == 'build':
            p.add_argument('--out', default='dist-zh', type=pathlib.Path)
    a = ap.parse_args(argv)
    up = a.upstream.read_bytes()
    if a.cmd == 'check':
        bad = verify(pack(entries(up)))
        for b in bad:
            print(b)
        print(f'{ASSET}: {"ok" if not bad else "BAD"}')
        return 1 if bad else 0
    data = pack(entries(up))
    bad = verify(data)
    if bad:
        for b in bad:
            print(b)
        return 1
    a.out.mkdir(parents=True, exist_ok=True)
    out = a.out / ASSET
    out.write_bytes(data)
    print(f'{out}  {len(data)} bytes  sha256 {hashlib.sha256(data).hexdigest()}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
