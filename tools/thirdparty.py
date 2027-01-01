#!/usr/bin/env python3
"""Rebuild the rootfs's outdated third-party libraries and programs from pinned upstream sources.

Shanling built OpenSSL, curl, zlib and the rest years before V1.39 shipped (docs/third-party.md). Each
component here is fetched from its upstream site, checked against the SHA-256 below, compiled with
a GCC 9 and glibc 2.28 toolchain that crosstool-NG builds from source for stock's ABI (MIPS32r2
little-endian, o32, -mfp64, -mnan=2008) and installed under the stock file names, so every symlink
and every consumer's DT_NEEDED resolves to it. Results are cached under ~/.cache/q2-thirdparty,
keyed by the source hash, the recipe's text and the toolchain, so a rebuild only recompiles what
changed. `check_abi` refuses a replacement that drops a symbol any stock program imports.

    python3 tools/thirdparty.py build [NAME...]   # build (or reuse) components, print their outputs
    python3 tools/thirdparty.py check STOCKFS     # check_abi of every INSTALL entry against an unpacked stock rootfs
"""
import ast, hashlib, inspect, json, os, pathlib, re, shutil, subprocess, sys, tarfile, urllib.request

CACHE = pathlib.Path(os.environ.get('Q2_THIRDPARTY_CACHE') or pathlib.Path.home()/'.cache/q2-thirdparty')
JOBS = os.environ.get('Q2_THIRDPARTY_JOBS') or os.environ.get('Q2_JOBS') or str(os.cpu_count() or 2)

# The toolchain: crosstool-NG (version, url, sha256) builds it from source with CTNG_CONFIG. Stock was built
# with Codescape GNU Tools 2020.06-01 for MIPS MTI Linux (GCC 9.3.0, glibc 2.28), whose download host is gone.
# This one is GCC 9.5 and glibc 2.28, the rootfs's glibc version, so nothing built with it asks for a symbol
# stock's glibc lacks, with that toolchain's defaults as stock's ELF headers show them: 2008 NaNs, 64-bit FP
# registers, programs that are not position-independent (--with-mips-plt), a 4.8 kernel at least.
CTNG = ('1.29.0', 'https://github.com/crosstool-ng/crosstool-ng/releases/download/crosstool-ng-1.29.0/crosstool-ng-1.29.0.tar.xz',
        '1e0c5efcf2af674993b74a1783fe78727c8d34b500ebab07eb1bb0a45c8fcc87')
CTNG_CONFIG = '''
CT_CONFIG_VERSION="4"
CT_EXPERIMENTAL=y
CT_OBSOLETE=y
# CT_PREFIX_DIR_RO is not set
# CT_LOG_PROGRESS_BAR is not set
CT_ARCH_MIPS=y
CT_ARCH_LE=y
CT_ARCH_ARCH="mips32r2"
CT_ARCH_FLOAT_HW=y
CT_TARGET_VENDOR="q2"
CT_KERNEL_LINUX=y
CT_LINUX_V_5_10=y
CT_GLIBC_V_2_28=y
CT_GLIBC_KERNEL_VERSION_CHOSEN=y
CT_GLIBC_MIN_KERNEL_VERSION="4.8.0"
CT_GCC_V_9=y
CT_CC_GCC_CORE_EXTRA_CONFIG_ARRAY="--with-nan=2008 --with-fp-32=64 --with-mips-plt"
CT_CC_GCC_EXTRA_CONFIG_ARRAY="--with-nan=2008 --with-fp-32=64 --with-mips-plt"
# CT_CC_LANG_CXX is not set
# CT_DEBUG_GDB is not set
'''
TRIPLE = 'mipsel-q2-linux-gnu'
# Stock's ABI. The stack guard: these components read what a network, a card or a song sends, and an overrun
# of a local array then ends the program instead of returning through what it wrote (stock's glibc has it).
ARCH = ['-EL', '-march=mips32r2', '-mabi=32', '-mhard-float', '-mfp64', '-mnan=2008', '-mabs=2008', '-fstack-protector-strong']
# The same bytes from the same sources: no build dates (SOURCE_DATE_EPOCH, the release's own date, is
# read by OpenSSL's buildinf.h and busybox's banner) and no build paths in debug info or __FILE__.
# OpenSSL's and FFmpeg's version strings would name the compiler's path, so their recipes keep it out,
# and replacements() stops on a file that names the cache.
REPRODUCIBLE = [f'-ffile-prefix-map={CACHE}=/q2-thirdparty']

# name: (version, url, sha256). Each upstream signs its releases; docs/third-party.md lists the keys
# the hashes were checked against.
SOURCES = {
    'openssl': ('1.1.1w', 'https://github.com/openssl/openssl/releases/download/OpenSSL_1_1_1w/openssl-1.1.1w.tar.gz',
                'cf3098950cb4d853ad95c0841f1f9c6d3dc102dccfcacd521d93925208b76ac8'),
    'zlib': ('1.4', 'https://zlib.net/zlib-1.4.tar.gz',
             '02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584'),
    'curl': ('8.24.0', 'https://curl.se/download/curl-8.24.0.tar.xz',
             'fc2186817a3966cc99567da5d7284bcd5ed0538d654a634f666ebeeeebe4b174'),
    'mbedtls': ('3.6.8', 'https://github.com/Mbed-TLS/mbedtls/releases/download/mbedtls-3.6.8/mbedtls-3.6.8.tar.bz2',
                'bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b'),
    'busybox': ('1.38.0', 'https://busybox.net/downloads/busybox-1.38.0.tar.bz2',
                '34f9ea6ff8636f2c9241153b9114eefa9e65674a45318ae1ef95bb5f31c53bb2'),
    'libnl': ('3.5.0', 'https://github.com/thom311/libnl/releases/download/libnl3_5_0/libnl-3.5.0.tar.gz',
              '352133ec9545da76f77e70ccb48c9d7e5324d67f6474744647a7ed382b5e05fa'),
    'wpa_supplicant': ('2.12.2', 'https://w1.fi/releases/wpa_supplicant-2.12.2.tar.gz',
                       '69355cba5418b1beefbb0ab1dee8516ad863b19abab942b22535b6cd113012c5'),
    'ffmpeg': ('4.2.11', 'https://ffmpeg.org/releases/ffmpeg-4.2.11.tar.xz',
               'd53f0ec8ebb8b03a9ca1efcb93f38ba3f1137b3dcc4ad3239809d511553c97f8'),
    'sqlite': ('3.55.0', 'https://www.sqlite.org/2026/sqlite-autoconf-3550000.tar.gz',
               '1d9c4569215c99f8e8e1c4a8aa405a89105de45bb1ce010a6bfba9dfa74049e8'),
    'libpng': ('1.2.59', 'https://download.sourceforge.net/libpng/libpng-1.2.59.tar.xz',
               'b4635f15b8adccc8ad0934eea485ef59cc4cae24d0f0300a9a941e51974ffcc7'),
    'libjpeg-turbo': ('3.2.2', 'https://github.com/libjpeg-turbo/libjpeg-turbo/releases/download/3.2.2/libjpeg-turbo-3.2.2.tar.gz',
                      '6d47c2b56790451c118a7a5d6a905c7a0f0ca51ba7adeaf5321f576d95ed385a'),
    'ntfs-3g': ('2026.12.17', 'https://download.tuxera.com/opensource/ntfs-3g_ntfsprogs-2026.12.17.tgz',
                'dc40c20fbfc559629155980c58e71e3565a127775129715e765e6ec940f5b774'),
}


def run(*cmd, cwd=None, env=None, log=None):
    """Run a build command, its output to log (or inherited); stop the build on failure."""
    out = open(log, 'a') if log else None
    try:
        subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, check=True, stdout=out, stderr=subprocess.STDOUT if out else None)
    except subprocess.CalledProcessError as e:
        tail = pathlib.Path(log).read_text(errors='replace')[-3000:] if log else ''
        sys.exit(f'thirdparty: {" ".join(map(str, cmd))} failed ({e.returncode})\n{tail}')
    finally:
        if out: out.close()


def need(value, message):
    """value, or stop with message when it is None."""
    if value is None:
        sys.exit(f'thirdparty: {message}')
    return value


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


FETCH_MAX = 64 << 20  # bytes of one download: the largest archive is under a quarter of it


def fetch(url, digest, name):
    """The file at url, downloaded once into the cache and checked against digest. One past FETCH_MAX stops there, and
    no part of a download that fails stays in the cache."""
    path = CACHE/'dl'/name
    if path.exists() and sha256(path) == digest:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f'thirdparty: fetching {url}', file=sys.stderr)
    part = path.with_suffix(path.suffix + '.part')
    try:
        with urllib.request.urlopen(url, timeout=600) as r, open(part, 'wb') as f:
            while block := r.read(1 << 20):
                if f.tell() + len(block) > FETCH_MAX:
                    sys.exit(f'thirdparty: {url} is over {FETCH_MAX >> 20} MB')
                f.write(block)
        got = sha256(part)
        if got != digest:
            sys.exit(f'thirdparty: {url} has SHA-256 {got}, expected {digest}')
        part.rename(path)
    finally:
        part.unlink(missing_ok=True)
    return path


def toolchain():
    """The toolchain's bin directory, built on first use (some minutes; crosstool-NG fetches GCC, glibc, binutils
    and the kernel's headers itself, each checked against the digest its release carries)."""
    root = CACHE/'toolchain'
    stamp = root/'.key'
    want = hashlib.sha256((CTNG[2] + CTNG_CONFIG).encode()).hexdigest()
    if not (stamp.exists() and stamp.read_text() == want):
        work = CACHE/'work/toolchain'
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        log = work/'toolchain.log'
        print(f'thirdparty: building the toolchain (log {log})', file=sys.stderr)
        run('tar', '-C', work, '-xJf', fetch(CTNG[1], CTNG[2], CTNG[1].rsplit('/', 1)[-1]))
        src = work/f'crosstool-ng-{CTNG[0]}'
        env = dict(os.environ)
        if not shutil.which('help2man'):  # its configure asks for it and nothing runs it
            (work/'bin').mkdir()
            (work/'bin/help2man').write_text('#!/bin/sh\n')
            (work/'bin/help2man').chmod(0o755)
            env['PATH'] = f'{work/"bin"}:{env["PATH"]}'
        run('./configure', '--enable-local', cwd=src, env=env, log=log)
        run('make', f'-j{JOBS}', cwd=src, env=env, log=log)
        (work/'defconfig').write_text(CTNG_CONFIG + f'CT_PREFIX_DIR="{root}"\nCT_LOCAL_TARBALLS_DIR="{CACHE/"dl"}"\n')
        run(src/'ct-ng', 'defconfig', cwd=work, env=env, log=log)
        run(src/'ct-ng', f'build.{JOBS}', cwd=work, env=env, log=log)
        stamp.write_text(want)
        shutil.rmtree(work)
    return root/'bin'


def unpack(name, work):
    """A fresh copy of name's source tree in work/src."""
    version, url, digest = SOURCES[name]
    archive = fetch(url, digest, url.rsplit('/', 1)[-1])
    src = work/'src'
    shutil.rmtree(src, ignore_errors=True)
    src.mkdir(parents=True)
    with tarfile.open(archive) as t:
        top = {m.name.split('/', 1)[0] for m in t.getmembers()}
        if len(top) != 1:
            sys.exit(f'thirdparty: {archive.name} has no single top directory')
        t.extractall(src, filter='data')
    return src/top.pop()


def epoch(name):
    """The newest modification time in name's source archive: its release date."""
    version, url, digest = SOURCES[name]
    with tarfile.open(fetch(url, digest, url.rsplit('/', 1)[-1])) as t:
        return max(m.mtime for m in t.getmembers())


class Env:
    """Cross-compilation settings for a recipe: tool paths and flags, staged dependencies."""
    def __init__(self, deps, epoch):
        bindir = toolchain()
        self.bin = bindir
        self.cc = f'{bindir}/{TRIPLE}-gcc ' + ' '.join(ARCH + REPRODUCIBLE)
        self.deps = deps
        inc = ' '.join(f'-I{d}/usr/include' for d in deps.values())
        lib = ' '.join(f'-L{d}/usr/lib -Wl,-rpath-link,{d}/usr/lib' for d in deps.values())
        self.vars = dict(os.environ, CC=self.cc, CPP=self.cc + ' -E', AR=f'{bindir}/{TRIPLE}-ar',
                         RANLIB=f'{bindir}/{TRIPLE}-ranlib', STRIP=f'{bindir}/{TRIPLE}-strip',
                         NM=f'{bindir}/{TRIPLE}-nm', LD=f'{bindir}/{TRIPLE}-ld',
                         CFLAGS='-O2 -pipe', CPPFLAGS=inc, LDFLAGS=lib, SOURCE_DATE_EPOCH=str(epoch), TZ='UTC',
                         PATH=f'{bindir}:{os.environ["PATH"]}',
                         PKG_CONFIG_LIBDIR=':'.join(f'{d}/usr/lib/pkgconfig' for d in deps.values()) or '/nonexistent',
                         PKG_CONFIG_SYSROOT_DIR='')
        self.vars.pop('PKG_CONFIG_PATH', None)
        self.host = 'mipsel-linux-gnu'


# Recipes: each builds one component from src and installs it under stage (a DESTDIR with prefix
# /usr). A recipe's source text is part of its cache key, so editing one rebuilds that component.

# Parts of OpenSSL no program in the rootfs calls (check_abi proves it: each takes its exports with
# it), and where most advisories since 1.1.1w's end of life are: binary-field curves, SM2, DTLS, CMS,
# time stamping, certificate transparency. (Stock libcurl imports SRP, so it stays.)
OPENSSL_OMIT = ['no-ec2m', 'no-sm2', 'no-dtls', 'no-cms', 'no-ts', 'no-ct']


def build_openssl(src, stage, env, log):
    # Stock's configuration (strings in its libcrypto): linux-generic32, so no assembly, -O3.
    # OPENSSLDIR is /etc/ssl, where the rootfs keeps openssl.cnf; stock's named its build host.
    # OpenSSL_version's "compiler:" string is CC and these flags: the compiler by its name on PATH, and no
    # REPRODUCIBLE, whose text is the cache's path (the sources compile by relative names, so __FILE__ has none).
    run('./Configure', 'linux-generic32', 'shared', '--prefix=/usr', '--openssldir=/etc/ssl',
        '--libdir=lib', '-DOPENSSL_USE_NODELETE', 'no-tests', *OPENSSL_OMIT, *ARCH, '-O3',
        cwd=src, env=dict(env.vars, CC=f'{TRIPLE}-gcc', CFLAGS='', CPPFLAGS='', LDFLAGS=''), log=log)
    run('make', f'-j{JOBS}', cwd=src, env=env.vars, log=log)
    run('make', 'install_sw', f'DESTDIR={stage}', cwd=src, env=env.vars, log=log)


def build_zlib(src, stage, env, log):
    run('./configure', '--prefix=/usr', '--shared', cwd=src, env=dict(env.vars, CHOST=env.host), log=log)
    run('make', f'-j{JOBS}', 'libz.so.1.4', cwd=src, env=env.vars, log=log)
    run('make', 'install', f'DESTDIR={stage}', cwd=src, env=env.vars, log=log)


def autotools(src, stage, env, log, *options, make=()):
    """configure, make and make install for a cross build to stage."""
    run('./configure', f'--host={env.host}', '--prefix=/usr', '--disable-static', '--enable-shared', *options,
        cwd=src, env=env.vars, log=log)
    run('make', f'-j{JOBS}', *make, cwd=src, env=env.vars, log=log)
    run('make', 'install', f'DESTDIR={stage}', cwd=src, env=env.vars, log=log)


# mbedTLS features libcurl's TLS client does not use: the server side, DTLS, ciphers and modes no
# TLS 1.2 or 1.3 suite needs, certificate writing, self tests. Fewer bytes, less to attack.
MBEDTLS_UNSET = '''
    MBEDTLS_HAVE_TIME_DATE MBEDTLS_SSL_SRV_C MBEDTLS_SSL_PROTO_DTLS MBEDTLS_SSL_DTLS_ANTI_REPLAY
    MBEDTLS_SSL_DTLS_HELLO_VERIFY MBEDTLS_SSL_DTLS_CLIENT_PORT_REUSE MBEDTLS_SSL_DTLS_CONNECTION_ID
    MBEDTLS_SSL_DTLS_SRTP MBEDTLS_SSL_COOKIE_C MBEDTLS_SSL_TICKET_C MBEDTLS_SSL_CACHE_C
    MBEDTLS_CAMELLIA_C MBEDTLS_ARIA_C MBEDTLS_DES_C MBEDTLS_ECJPAKE_C MBEDTLS_KEY_EXCHANGE_ECJPAKE_ENABLED
    MBEDTLS_NIST_KW_C MBEDTLS_CMAC_C MBEDTLS_RIPEMD160_C MBEDTLS_LMS_C MBEDTLS_PKCS7_C
    MBEDTLS_CIPHER_MODE_CFB MBEDTLS_CIPHER_MODE_OFB MBEDTLS_CIPHER_MODE_XTS
    MBEDTLS_X509_CRT_WRITE_C MBEDTLS_X509_CSR_WRITE_C MBEDTLS_X509_CREATE_C MBEDTLS_X509_CSR_PARSE_C
    MBEDTLS_PEM_WRITE_C MBEDTLS_SELF_TEST MBEDTLS_VERSION_FEATURES
    MBEDTLS_PSA_CRYPTO_STORAGE_C MBEDTLS_PSA_ITS_FILE_C MBEDTLS_TIMING_C MBEDTLS_NET_C
    MBEDTLS_ECP_DP_SECP192R1_ENABLED MBEDTLS_ECP_DP_SECP224R1_ENABLED MBEDTLS_ECP_DP_SECP192K1_ENABLED
    MBEDTLS_ECP_DP_SECP224K1_ENABLED MBEDTLS_ECP_DP_SECP256K1_ENABLED MBEDTLS_ECP_DP_BP256R1_ENABLED
    MBEDTLS_ECP_DP_BP384R1_ENABLED MBEDTLS_ECP_DP_BP512R1_ENABLED MBEDTLS_ECP_DP_CURVE448_ENABLED
    MBEDTLS_CCM_C MBEDTLS_SHA3_C MBEDTLS_PKCS5_C MBEDTLS_PKCS12_C MBEDTLS_PK_RSA_ALT_SUPPORT
    MBEDTLS_KEY_EXCHANGE_PSK_ENABLED MBEDTLS_KEY_EXCHANGE_DHE_PSK_ENABLED MBEDTLS_KEY_EXCHANGE_ECDHE_PSK_ENABLED
    MBEDTLS_KEY_EXCHANGE_RSA_PSK_ENABLED MBEDTLS_KEY_EXCHANGE_ECDH_ECDSA_ENABLED MBEDTLS_KEY_EXCHANGE_ECDH_RSA_ENABLED
    MBEDTLS_SSL_TLS1_3_KEY_EXCHANGE_MODE_PSK_ENABLED MBEDTLS_SSL_RENEGOTIATION
'''.split()


def build_mbedtls(src, stage, env, log):
    # A static, position-independent library linked into libcurl only (docs/third-party.md#curl).
    # Without MBEDTLS_HAVE_TIME_DATE no certificate's dates are checked: the Q2's clock may be unset
    # or years off, and past 2038 its 32-bit time wraps.
    for option in MBEDTLS_UNSET:
        run('python3', 'scripts/config.py', 'unset', option, cwd=src, log=log)
    run('make', f'-j{JOBS}', '-C', 'library', 'static', cwd=src,
        env=dict(env.vars, CFLAGS='-O2 -fPIC -ffunction-sections -fdata-sections'), log=log)
    for d in ('include', 'lib'):
        (stage/'usr'/d).mkdir(parents=True, exist_ok=True)
    shutil.copytree(src/'include', stage/'usr/include', dirs_exist_ok=True)
    for a in ('libmbedtls.a', 'libmbedx509.a', 'libmbedcrypto.a'):
        shutil.copy(src/'library'/a, stage/'usr/lib'/a)


def build_curl(src, stage, env, log):
    # Stock's libcurl 7.73.0 was built with OpenSSL 1.1.1, which curl 8.18 and later do not support,
    # so TLS is mbedTLS, linked in statically and kept out of libcurl's exports (gc-sections drops
    # what curl does not call). Symbols stay versioned CURL_OPENSSL_4, the version demo imports.
    # Protocols: http, https and file, the schemes demo and the payload use (stock built 18 more);
    # no NTLM, Kerberos or SPNEGO; no DNS over HTTPS, Alt-Svc, MIME posts or .netrc, none of which demo
    # sets (it imports the easy and slist calls alone). CA paths come from the caller (CURLOPT_CAINFO), as stock's.
    env.vars['CFLAGS'] += ' -ffunction-sections -fdata-sections'
    env.vars['LDFLAGS'] += ' -Wl,--gc-sections'
    autotools(src, stage, env, log, f'--with-mbedtls={env.deps["mbedtls"]}/usr', f'--with-zlib={env.deps["zlib"]}/usr',
              '--enable-versioned-symbols=OPENSSL_', '--enable-threaded-resolver', '--enable-ipv6',
              *(f'--disable-{p}' for p in ('dict', 'ftp', 'gopher', 'imap', 'pop3', 'rtsp', 'smb', 'smtp', 'telnet',
                                           'tftp', 'mqtt', 'ipfs', 'websockets', 'ldap', 'ldaps', 'ntlm',
                                           'kerberos-auth', 'negotiate-auth', 'aws', 'docs', 'doh', 'alt-svc',
                                           'mime', 'form-api', 'netrc')),
              '--without-libpsl', '--without-brotli', '--without-zstd', '--without-nghttp2', '--without-libidn2',
              '--without-libssh2', '--without-librtmp', '--without-ca-bundle', '--without-ca-path',
              '--without-ca-fallback')


def build_sqlite(src, stage, env, log):
    # Stock's options (sqlite3_compileoption_get): FTS3, R*Tree, synchronous FULL, the system malloc.
    # Nothing in the rootfs uses JSON, the math functions or extensions, which 3.19.3 did not build in.
    autotools(src, stage, env, log, '--fts3', '--rtree', '--disable-json', '--disable-math', '--disable-load-extension',
              '--disable-readline', '--disable-static-shell')


def build_libpng(src, stage, env, log):
    autotools(src, stage, env, log)


def build_libjpeg_turbo(src, stage, env, log):
    # WITH_JPEG7: libjpeg 7's structures, soname and symbol versions, which demo and display_logo were built
    # against. The library alone, in C: its MIPS SIMD is for Loongson's 64-bit cores.
    run('cmake', '-S', src, '-B', src/'build', '-G', 'Unix Makefiles', '-DCMAKE_SYSTEM_NAME=Linux', '-DCMAKE_SYSTEM_PROCESSOR=mipsel',
        '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_INSTALL_PREFIX=/usr', '-DCMAKE_INSTALL_LIBDIR=lib', '-DWITH_JPEG7=1',
        '-DWITH_SIMD=0', '-DWITH_TURBOJPEG=0', '-DWITH_TOOLS=0', '-DENABLE_STATIC=0', '-DCMAKE_SKIP_INSTALL_RPATH=1', env=env.vars, log=log)
    run('make', '-C', src/'build', f'-j{JOBS}', env=env.vars, log=log)
    run('make', '-C', src/'build', 'install', f'DESTDIR={stage}', env=env.vars, log=log)


def build_ntfs_3g(src, stage, env, log):
    # Stock's: its own FUSE, no ACLs. Without plugins, which stock looked for in a folder of its build host.
    # mkntfs is built beside it for test/thirdparty.py.
    # The library takes stock's soname (upstream's is .so.93): ntfs-3g is its only user, and both are replaced.
    run('./configure', f'--host={env.host}', '--prefix=/usr', '--disable-static', '--disable-ldconfig',
        '--disable-mount-helper', '--disable-plugins', '--with-fuse=internal', '--without-uuid', '--without-hd',
        cwd=src, env=env.vars, log=log)
    for goal in ([], ['install', f'DESTDIR={stage}']):
        run('make', f'-j{JOBS}', 'LIBNTFS_3G_VERSION=88', *goal, cwd=src, env=env.vars, log=log)


def build_libnl(src, stage, env, log):
    # Only to compile and link wpa_supplicant against: the rootfs keeps stock's libnl 3 (the same
    # sonames, libnl-3.so.200 and libnl-genl-3.so.200; check_abi confirms stock's provides every import).
    run('./configure', f'--host={env.host}', '--prefix=/usr', '--disable-static', '--disable-cli', '--disable-debug',
        # configure insists on flex and bison, which only libnl-route's grammars (not built) use
        cwd=src, env=dict(env.vars, FLEX='flex', YACC='bison -y'), log=log)
    run('make', f'-j{JOBS}', 'lib/libnl-3.la', 'lib/libnl-genl-3.la', cwd=src, env=env.vars, log=log)
    (stage/'usr/lib').mkdir(parents=True)
    shutil.copytree(src/'include/netlink', stage/'usr/include/libnl3/netlink')
    for so in ('libnl-3.so', 'libnl-genl-3.so'):
        real = sorted((src/'lib/.libs').glob(so + '.200.*'))[0]
        shutil.copy(real, stage/'usr/lib'/(so + '.200'))
        (stage/'usr/lib'/so).symlink_to(so + '.200')


# Stock 2.9's features, as its strings and its -h show them: nl80211, wext and wired, WPA2/WPA3 (SAE, OWE),
# WEP, the common EAP methods over OpenSSL, WPS, 802.11r, Hotspot 2.0, AP and mesh modes, TDLS, FILS,
# autoscan and bgscan, a debug file (-f) and matched interfaces (-M); no D-Bus (the rootfs's has no D-Bus
# service for it), no P2P or DPP.
WPA_CONFIG = '''
CONFIG_DRIVER_WEXT=y
CONFIG_DRIVER_NL80211=y
CONFIG_DRIVER_WIRED=y
CONFIG_DEBUG_FILE=y
CONFIG_MATCH_IFACE=y
CONFIG_LIBNL32=y
CONFIG_IEEE8021X_EAPOL=y
CONFIG_EAP_MD5=y
CONFIG_EAP_MSCHAPV2=y
CONFIG_EAP_TLS=y
CONFIG_EAP_PEAP=y
CONFIG_EAP_TTLS=y
CONFIG_EAP_GTC=y
CONFIG_EAP_OTP=y
CONFIG_EAP_LEAP=y
CONFIG_WPS=y
CONFIG_PKCS12=y
CONFIG_IPV6=y
CONFIG_CTRL_IFACE=y
CONFIG_SAE=y
CONFIG_OWE=y
CONFIG_WEP=y
CONFIG_BACKEND=file
CONFIG_IEEE80211R=y
CONFIG_IEEE80211AC=y
CONFIG_DEBUG_SYSLOG=y
CONFIG_INTERWORKING=y
CONFIG_HS20=y
CONFIG_AP=y
CONFIG_MESH=y
CONFIG_TDLS=y
CONFIG_FILS=y
CONFIG_AUTOSCAN_EXPONENTIAL=y
CONFIG_AUTOSCAN_PERIODIC=y
CONFIG_BGSCAN_SIMPLE=y
CONFIG_BGSCAN_LEARN=y
CONFIG_TLS=openssl
CONFIG_BUILD_WPA_CLIENT_SO=y
'''


# Smart Wi-Fi hands the last association's MHz back to one initial scan (patch/smart_wifi.c).
# /run is root-owned tmpfs. Keep this out of initial_freq_list: SAVE_CONFIG would write it
# to the shared network file, which stock's 2.9 could no longer read. Normal scans, manual
# requests and the configured frequency lists take precedence. On a miss let the supplicant
# itself start the full scan immediately, without another poller or a race with a new join.
WPA_RECONNECT = {
    'wpa_supplicant.c': ('wpa_s->new_connection = 0;', """wpa_s->new_connection = 0;
        if (os_strcmp(wpa_s->ifname, "wlan0") == 0) {
            FILE *f = fopen("/run/q2-wifi-joined", "wb");
            if (f) {
                fwrite(&wpa_s->assoc_freq, sizeof(wpa_s->assoc_freq), 1, f);
                fclose(f);
            }
        }"""),
    'wpa_supplicant_i.h': ('int *last_scan_freqs;', 'bool q2_short_scan;\n\tint *last_scan_freqs;'),
    'scan.c': ('/* Use current associated channel? */', """wpa_s->q2_short_scan = false;
    if (wpa_s->last_scan_req == INITIAL_SCAN_REQ && os_strcmp(wpa_s->ifname, "wlan0") == 0) {
        FILE *f = fopen("/run/q2-wifi-first", "rb");
        if (f) {
            int mhz[2] = { 0, 0 };
            unlink("/run/q2-wifi-first");
            if (!params.freqs && !wpa_s->conf->scan_cur_freq &&
                wpa_supplicant_enabled_networks(wpa_s) == 1 &&
                fread(mhz, sizeof(int), 1, f) == 1 &&
                ((mhz[0] >= 2412 && mhz[0] <= 2484) ||
                 (mhz[0] >= 5000 && mhz[0] <= 5885))) {
                params.freqs = os_memdup(mhz, sizeof(mhz));
                wpa_s->q2_short_scan = params.freqs != NULL;
            }
            fclose(f);
        }
    }

    /* Use current associated channel? */"""),
    'events.c': ('if (wpa_supplicant_req_sched_scan(wpa_s))', """if (wpa_s->q2_short_scan &&
                wpa_s->last_scan_req == INITIAL_SCAN_REQ) {
                wpa_s->q2_short_scan = false;
                wpa_supplicant_req_new_scan(wpa_s, 0, 0);
            } else if (wpa_supplicant_req_sched_scan(wpa_s))"""),
}


# WPA3-only networks (docs/internals.md#wi-fi-security). Demo knows no security name but WPA-PSK, so SAE is
# added to its networks here, whichever of key_mgmt and psk it sends first; a raw hexadecimal psk can't do SAE.
# The file keeps saying WPA-PSK: demo reads a saved password only beside exactly that, and sends a network
# saved as SAE back as an open one. SAE, and the management frame protection it needs, is used only where the
# network offers no WPA2-PSK, so every other join is as it was.
WPA_WPA3 = {
    'config.c': ('\tssid->was_recently_reconfigured = true;\n', """\tssid->was_recently_reconfigured = true;
	if (ssid->passphrase && (ssid->key_mgmt & WPA_KEY_MGMT_PSK))
		ssid->key_mgmt |= WPA_KEY_MGMT_SAE;
"""),
    'config_file.c': ('\tvalue = wpa_config_get(ssid, "key_mgmt");\n', """\tint key_mgmt = ssid->key_mgmt;
	if (ssid->passphrase && (key_mgmt & WPA_KEY_MGMT_SAE))
		ssid->key_mgmt = (key_mgmt & ~WPA_KEY_MGMT_SAE) | WPA_KEY_MGMT_PSK;
	value = wpa_config_get(ssid, "key_mgmt");
	ssid->key_mgmt = key_mgmt;
"""),
    'events.c': ('\t\tif ((ie.capabilities & WPA_CAPABILITY_MFPR) &&\n', """\t\tif ((ie.capabilities & WPA_CAPABILITY_MFPR) &&
		    !(ssid->ieee80211w == MGMT_FRAME_PROTECTION_DEFAULT &&
		      (ie.key_mgmt & ssid->key_mgmt & WPA_KEY_MGMT_SAE)) &&
"""),
    'wpa_supplicant.c': ("""\t} else if (sel & WPA_KEY_MGMT_SAE) {
		wpa_s->key_mgmt = WPA_KEY_MGMT_SAE;
""", """\t} else if ((sel & WPA_KEY_MGMT_SAE) && !(sel & WPA_KEY_MGMT_PSK)) {
		wpa_s->key_mgmt = WPA_KEY_MGMT_SAE;
		if (ssid->ieee80211w == MGMT_FRAME_PROTECTION_DEFAULT &&
		    wpas_get_ssid_pmf(wpa_s, ssid) == NO_MGMT_FRAME_PROTECTION)
			ssid->ieee80211w = MGMT_FRAME_PROTECTION_OPTIONAL;
"""),
    # The RTL8733BS driver runs SAE through external auth without necessarily advertising it.
    '../src/drivers/driver_nl80211_capa.c': ('\tif (flags & NL80211_FEATURE_SAE)\n\t\tcapa->flags |= WPA_DRIVER_FLAGS_SAE;\n',
                                             '\tcapa->flags |= WPA_DRIVER_FLAGS_SAE;\n'),
}


def build_wpa_supplicant(src, stage, env, log):
    d = src/'wpa_supplicant'
    for label, patches in (('Smart Wi-Fi', WPA_RECONNECT), ('WPA3 joins', WPA_WPA3)):
        for file, (old, new) in patches.items():
            source = (d/file).read_text()
            if source.count(old) != 1:
                sys.exit(f'thirdparty: unexpected wpa_supplicant/{file} for {label}')
            (d/file).write_text(source.replace(old, new))
    ssl, nl = env.deps['openssl'], env.deps['libnl']
    (d/'.config').write_text(WPA_CONFIG + f'CFLAGS += -I{ssl}/usr/include -I{nl}/usr/include/libnl3\n'
                             f'LIBS += -L{ssl}/usr/lib -L{nl}/usr/lib\n')
    make = {k: v for k, v in env.vars.items() if k not in ('CFLAGS', 'CPPFLAGS', 'LDFLAGS')}
    make.update(PKG_CONFIG='false', CFLAGS='-O2 -pipe -MMD')  # from the environment, so .config's CFLAGS += add to it
    run('make', f'-j{JOBS}', 'wpa_supplicant', 'wpa_cli', 'libwpa_client.so', f'CC={env.cc}', 'V=1', cwd=d, env=make, log=log)
    (stage/'usr/sbin').mkdir(parents=True)
    (stage/'usr/lib').mkdir(parents=True)
    for exe in ('wpa_supplicant', 'wpa_cli'):
        shutil.copy(d/exe, stage/'usr/sbin'/exe)
    shutil.copy(d/'libwpa_client.so', stage/'usr/lib/libwpa_client.so')


# Stock FFmpeg 4.2.2's configuration (ffmpeg -version, a buildroot build) less the build-host paths.
# A 4.2 point release keeps every library's version (libavcodec 58.54.100 and the rest).
FFMPEG_CONFIG = '''
    --disable-static --enable-shared --prefix=/usr --enable-avfilter --disable-version3 --enable-logging
    --enable-optimizations --disable-extra-warnings --enable-avdevice --enable-avcodec --enable-avformat
    --enable-network --disable-gray --enable-swscale-alpha --disable-small --enable-dct --enable-fft
    --enable-mdct --enable-rdft --disable-crystalhd --disable-dxva2 --enable-runtime-cpudetect
    --disable-hardcoded-tables --disable-mipsdsp --disable-mipsdspr2 --disable-msa --enable-hwaccels
    --disable-cuda --disable-cuvid --disable-nvenc --disable-avisynth --disable-frei0r
    --disable-libopencore-amrnb --disable-libopencore-amrwb --disable-libdc1394 --disable-libgsm
    --disable-libilbc --disable-libvo-amrwbenc --disable-symver --disable-doc --disable-gpl --disable-nonfree
    --enable-ffmpeg --disable-ffplay --enable-avresample --disable-ffprobe --disable-postproc --enable-swscale
    --enable-indevs --disable-alsa --enable-outdevs --enable-pthreads --enable-zlib --disable-bzlib
    --disable-libfdk-aac --disable-libcdio --disable-gnutls --enable-openssl --disable-libdrm
    --disable-libopenh264 --disable-vaapi --disable-vdpau --disable-mmal --disable-omx --disable-omx-rpi
    --disable-libopencv --disable-libopus --disable-libvpx --disable-libass --disable-libbluray --disable-libmfx
    --disable-librtmp --disable-libmp3lame --disable-libmodplug --disable-libspeex --disable-libtheora
    --disable-libwavpack --disable-iconv --disable-libfreetype --disable-fontconfig --disable-libopenjpeg
    --disable-libx264 --disable-libx265 --disable-libdav1d --disable-x86asm --disable-mmx --disable-sse
    --disable-sse2 --disable-sse3 --disable-ssse3 --disable-sse4 --disable-sse42 --disable-avx --disable-avx2
    --disable-armv6 --disable-armv6t2 --disable-vfp --disable-neon --enable-mipsfpu --disable-altivec
    --extra-libs=-latomic --enable-pic --cpu=generic
'''.split()


def build_ffmpeg(src, stage, env, log):
    ssl, z = env.deps['openssl'], env.deps['zlib']
    run('./configure', '--enable-cross-compile', f'--cross-prefix={env.bin}/{TRIPLE}-', '--arch=mipsel',
        '--target-os=linux', '--host-cc=gcc', f'--cc={env.cc}', '--pkg-config=pkg-config', *FFMPEG_CONFIG,
        f'--extra-cflags=-I{ssl}/usr/include -I{z}/usr/include',
        f'--extra-ldflags=-L{ssl}/usr/lib -L{z}/usr/lib -Wl,-rpath-link,{ssl}/usr/lib:{z}/usr/lib',
        # FFmpeg 4.2 finds OpenSSL 1.1 by its openssl.pc alone (its fallback test names 1.0's SSL_library_init)
        cwd=src, env=dict(env.vars, PKG_CONFIG_LIBDIR=f'{ssl}/usr/lib/pkgconfig', PKG_CONFIG_SYSROOT_DIR=str(ssl)), log=log)
    config = src/'config.h'  # FFMPEG_CONFIGURATION, which ffmpeg -version prints, is the line above with its paths
    config.write_text(config.read_text().replace(str(CACHE), '/q2-thirdparty'))
    run('make', f'-j{JOBS}', cwd=src, env=env.vars, log=log)
    run('make', 'install', f'DESTDIR={stage}', cwd=src, env=env.vars, log=log)


# Stock busybox 1.31.1's applets (busybox --list); the rebuilt one has exactly these.
BUSYBOX_APPLETS = '''
    [ [[ addgroup adduser ar arch arp arping ash awk base64 basename bc blkid bunzip2 bzcat cat chattr
    chgrp chmod chown chroot chrt chvt cksum clear cmp cp cpio crond crontab cut date dc dd deallocvt
    delgroup deluser devmem df dhcprelay diff dirname dmesg dnsd dnsdomainname dos2unix du dumpkmap
    dumpleases echo egrep eject env ether-wake expr factor fallocate false fbset fdflush fdformat fdisk
    fgrep find flock fold free freeramdisk fsck fsfreeze fstrim fuser getopt getty grep gunzip gzip halt
    hdparm head hexdump hexedit hostid hostname hwclock i2cdetect i2cdump i2cget i2cset i2ctransfer id
    ifconfig ifdown ifup inetd init insmod install ip ipaddr ipcrm ipcs iplink ipneigh iproute iprule
    iptunnel kill killall killall5 last less link linux32 linux64 linuxrc ln loadfont loadkmap login
    logname losetup ls lsattr lsmod lsof lspci lsscsi lsusb lzcat lzma lzopcat makedevs md5sum mdev mesg
    microcom mkdir mkdosfs mke2fs mkfifo mknod mkpasswd mkswap mktemp modinfo more mount mountpoint mt
    mv nameif netstat nice nl nohup nologin nproc nslookup nuke od openvt partprobe passwd paste patch
    pgrep pidof ping ping6 pipe_progress pivot_root poweroff printenv printf ps pwd rdate readlink
    readprofile realpath reboot renice reset resize resume rm rmdir rmmod route rtcwake run-init
    run-parts runlevel sed seq setarch setconsole setfattr setkeycodes setlogcons setpriv setserial setsid
    sh sha1sum sha256sum sha3sum sha512sum shred sleep sort start-stop-daemon strings stty su sulogin
    svc svok swapoff swapon switch_root sync tail tar tc tee telnet test tftp time top touch tr
    traceroute true truncate ts tty ubirename udhcpc udhcpd uevent umount uname uniq unix2dos unlink
    unlzma unlzop unxz unzip uptime usleep uudecode uuencode vconfig vi vlock w watch watchdog wc wget
    which who whoami xargs xxd xz xzcat yes zcat
'''.split()


# What defconfig sets the other way from stock, as stock's own output shows:
# - its ash looks a command up along PATH (`type tar` says /bin/tar, and --list has no busybox), where defconfig's
#   runs its own applet first, over a card app's own tar or wget;
# - its wget does HTTPS itself, where defconfig's first tries an openssl program, which the rootfs does not have,
#   and then fails;
# - its lsmod prints a heading and the kernel's taint.
BUSYBOX_UNLIKE = {'FEATURE_SH_STANDALONE': False, 'FEATURE_WGET_OPENSSL': False,
                  'FEATURE_LSMOD_PRETTY_2_6_OUTPUT': True, 'FEATURE_CHECK_TAINTED_MODULE': True}


def build_busybox(src, stage, env, log):
    # defconfig (every applet, every feature) less the applets stock does not have: stock's set,
    # each with at least stock's features. Dynamically linked, as stock's.
    keep = set(BUSYBOX_APPLETS) | {'busybox'}  # its symbols are `busybox --list` itself and the ash switch BUSYBOX_UNLIKE turns off
    owner = {}  # applet -> the config symbol that builds it
    for f in src.rglob('*.c'):
        # //applet:IF_DEPMOD(IF_NOT_MODPROBE_SMALL(APPLET(depmod, ...))): each IF_ but the IF_NOT_ ones
        for chain, name in re.findall(r'//applet:\s*((?:IF_\w+\(\s*)+)APPLET\w*\(\s*([^,\s]+)', f.read_text(errors='replace')):
            owner.setdefault(name, set()).update(s for s in re.findall(r'IF_(\w+)', chain) if not s.startswith('NOT_'))
    run('make', 'defconfig', cwd=src, env=env.vars, log=log)
    applets = {}  # config symbol -> the applets it builds
    for name, syms in owner.items():
        for sym in syms:
            applets.setdefault(sym, set()).add(name)
    # A symbol is on when every applet it builds is stock's: INSMOD, not MODPROBE_SMALL (which adds modprobe and depmod).
    wanted = {sym for sym, names in applets.items() if names <= keep}
    config = (src/'.config').read_text()
    for sym in set().union(*owner.values()) - wanted:
        config = re.sub(rf'^CONFIG_{sym}=y$', f'# CONFIG_{sym} is not set', config, flags=re.M)
    for sym in wanted:  # defconfig leaves a few of stock's off (ar, nuke, unlzop)
        config = re.sub(rf'^# CONFIG_{sym} is not set$', f'CONFIG_{sym}=y', config, flags=re.M)
    # Where defconfig's applets would not do what stock's do (BUSYBOX_UNLIKE).
    for sym, on in BUSYBOX_UNLIKE.items():
        config = re.sub(rf'^(?:CONFIG_{sym}=y|# CONFIG_{sym} is not set)$', f'CONFIG_{sym}=y' if on else f'# CONFIG_{sym} is not set', config, flags=re.M)
    flags = ' '.join(ARCH + REPRODUCIBLE)
    config = re.sub(r'^CONFIG_EXTRA_CFLAGS=.*$', f'CONFIG_EXTRA_CFLAGS="{flags}"', config, flags=re.M)
    config = re.sub(r'^CONFIG_EXTRA_LDFLAGS=.*$', f'CONFIG_EXTRA_LDFLAGS="{flags}"', config, flags=re.M)
    config = re.sub(r'^CONFIG_CROSS_COMPILER_PREFIX=.*$', f'CONFIG_CROSS_COMPILER_PREFIX="{env.bin}/{TRIPLE}-"', config, flags=re.M)
    (src/'.config').write_text(config)
    run('sh', '-c', 'yes "" | make oldconfig', cwd=src, env=env.vars, log=log)
    plain = {k: v for k, v in env.vars.items() if k not in ('CC', 'CPP', 'AR', 'RANLIB', 'STRIP', 'NM', 'LD', 'CFLAGS', 'CPPFLAGS', 'LDFLAGS')}
    run('make', f'-j{JOBS}', 'busybox', cwd=src, env=plain, log=log)
    names = (src/'include/applet_tables.h').read_text()
    table = need(re.search(r'applet_names\[\] ALIGN1 = ""(.*?);', names, re.S), 'busybox: no applet table').group(1)
    built = sorted(re.findall(r'^"([^"]+)" "\\0"$', table, re.M))
    if built != sorted(BUSYBOX_APPLETS):
        sys.exit(f'thirdparty: busybox applets differ from stock: missing {sorted(set(BUSYBOX_APPLETS) - set(built))}, extra {sorted(set(built) - set(BUSYBOX_APPLETS))}')
    (stage/'bin').mkdir(parents=True)
    shutil.copy(src/'busybox', stage/'bin/busybox')
    shutil.copy(src/'.config', stage/'busybox.config')


RECIPES = {'openssl': (build_openssl, []),
           'zlib': (build_zlib, []),
           'mbedtls': (build_mbedtls, []), 'curl': (build_curl, ['mbedtls', 'zlib']),
           'sqlite': (build_sqlite, []),
           'libpng': (build_libpng, ['zlib']),
           'libjpeg-turbo': (build_libjpeg_turbo, []),
           'ntfs-3g': (build_ntfs_3g, []),
           'busybox': (build_busybox, []),
           'libnl': (build_libnl, []), 'wpa_supplicant': (build_wpa_supplicant, ['openssl', 'libnl']),
           'ffmpeg': (build_ffmpeg, ['openssl', 'zlib'])}


# Each top-level function's and class's text as this module was imported (inspect.getsource rereads
# the file, which may have been edited since), for the cache key.
_TEXT = pathlib.Path(__file__).read_text()
CODE = {n.name: ast.get_source_segment(_TEXT, n) for n in ast.parse(_TEXT).body
        if isinstance(n, (ast.FunctionDef, ast.ClassDef))}


def key(name, deps):
    """The cache key: the source, the recipe's text and that of the module-level helpers and constants
    it names (autotools, BUSYBOX_APPLETS), the toolchain and flags, and each dependency's key. The cache's own
    path, which REPRODUCIBLE names, is left out: a key is the same wherever the cache is, and so is FFmpeg's
    configuration line, which names its dependencies' directories."""
    fn, _ = RECIPES[name]
    parts = [SOURCES[name][2], CTNG[2], CTNG_CONFIG, ' '.join(ARCH + REPRODUCIBLE), CODE['Env'], *sorted(deps.items())]
    seen, todo = set(), [fn]
    while todo:
        f = todo.pop()
        if f.__name__ in seen:
            continue
        seen.add(f.__name__)
        parts.append(CODE[f.__name__])
        for n in f.__code__.co_names:
            v = globals().get(n)
            if inspect.isfunction(v) and v.__module__ == __name__ and n not in ('run', 'toolchain'):
                todo.append(v)
            elif isinstance(v, (str, list, tuple, dict)) and n not in ('SOURCES', 'CTNG', 'ARCH', 'CACHE', 'JOBS'):
                parts.append(f'{n}={v!r}')
    h = hashlib.sha256()
    for part in parts:
        h.update(str(part).replace(str(CACHE), '').encode() + b'\0')
    return h.hexdigest()[:16]


def build(name, done=None):
    """name's staged install tree, built (with its dependencies) unless cached."""
    done = {} if done is None else done
    if name in done:
        return done[name]
    fn, needs = RECIPES[name]
    deps = {d: build(d, done) for d in needs}
    k = key(name, {d: p.name for d, p in deps.items()})
    stage = CACHE/'out'/f'{name}-{SOURCES[name][0]}-{k}'
    if not (stage/'.done').exists():
        work = CACHE/'work'/name
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        log = work/'build.log'
        print(f'thirdparty: building {name} {SOURCES[name][0]} (log {log})', file=sys.stderr)
        src = unpack(name, work)
        fn(src, stage, Env(deps, epoch(name)), log)
        (stage/'.done').write_text(json.dumps(dict(version=SOURCES[name][0], sha256=SOURCES[name][2])))  # the stage is whole
        shutil.rmtree(work)
    done[name] = stage
    return stage


class Elf:
    """What the dynamic linker sees of one ELF file: its flags, NEEDED, and dynamic symbols."""
    def __init__(self, path):
        self.path = path
        header = subprocess.run(['readelf', '-hdA', '-W', path], capture_output=True, text=True).stdout
        self.flags = int(need(re.search(r'Flags:\s+(0x[0-9a-f]+)', header), f'{path}: not an ELF file').group(1), 16)
        fp = re.search(r'^FP ABI: (.+)$', header, re.M) or re.search(r'Tag_GNU_MIPS_ABI_FP: (.+)$', header, re.M)
        self.fp = fp.group(1).strip() if fp else None
        self.needed = re.findall(r'\(NEEDED\)\s+Shared library: \[(.+)\]', header)
        self.runpath = [p for m in re.findall(r'\((?:RPATH|RUNPATH)\)\s+Library r(?:un)?path: \[(.*)\]', header)
                        for p in m.split(':') if p]
        self.defined, self.undefined = {}, []
        table = subprocess.run(['readelf', '--dyn-syms', '-W', path], capture_output=True, text=True).stdout
        for line in table.splitlines():
            f = line.split()
            if len(f) < 8 or not f[0][:-1].isdigit() or f[3] in ('SECTION', 'FILE') or f[4] == 'LOCAL':
                continue
            name, version = need(re.match(r'([^@\s]+)(?:@@?([^\s]+))?', f[7]), f'{path}: {line}').groups()
            if f[6] == 'UND':
                self.undefined.append((name, version, f[4] == 'WEAK', f[3], int(f[2], 0)))
            else:
                self.defined.setdefault(name, []).append((version, f[3], int(f[2], 0)))


def resolve(root, elfs, name, runpath):
    """The real path (relative to root) of library name as the dynamic linker would find it."""
    for d in [*runpath, '/lib', '/usr/lib']:
        p = root/d.lstrip('/')/name
        while p.is_symlink():
            target = os.readlink(p)
            p = (root/target.lstrip('/')) if target.startswith('/') else p.parent/target
        if p.exists():
            rel = os.path.relpath(os.path.normpath(p), root)
            if rel in elfs:
                return rel
    return None


def unresolved(root, elfs):
    """Every (file, symbol@version) a file imports that no library in its NEEDED closure defines, and every
    imported data object whose size differs from its definition's (a copy relocation would truncate it)."""
    problems = set()
    for rel, elf in elfs.items():
        closure, queue = [], [rel]
        while queue:
            cur = queue.pop(0)
            for n in elfs[cur].needed:
                lib = resolve(root, elfs, n, elfs[cur].runpath)
                if lib is None:
                    problems.add((rel, f'missing library {n}'))
                elif lib not in closure:
                    closure.append(lib)
                    queue.append(lib)
        for name, version, weak, kind, size in elf.undefined:
            defs = [d for lib in closure for d in elfs[lib].defined.get(name, ())
                    if version is None or d[0] == version]
            if not defs:
                if not weak:
                    problems.add((rel, f'{name}@{version}' if version else name))
            elif kind == 'OBJECT' and size and defs[0][2] != size:
                problems.add((rel, f'{name}: object size {size}, defined as {defs[0][2]}'))
    return problems


def elf_files(root):
    """Every regular ELF file under root, by path relative to it."""
    found = {}
    for dirpath, _, files in os.walk(root):
        for f in files:
            p = pathlib.Path(dirpath)/f
            if p.is_symlink() or not p.is_file():
                continue
            with open(p, 'rb') as fh:
                if fh.read(4) != b'\x7fELF':
                    continue
            found[os.path.relpath(p, root)] = p
    return found


def check_abi(stock_root, replacements):
    """Problems with replacing stock_root's files by replacements ({rootfs path: new file}): a header
    or FP ABI that differs from the stock file's, a symbol some file imports that the replacements
    leave undefined, a data object whose size changed. Problems stock already had (a plugin's import
    from its host program) are not counted. An empty list means the swap keeps every stock import
    satisfied."""
    stock_root = pathlib.Path(stock_root)
    files = elf_files(stock_root)
    before = {rel: Elf(p) for rel, p in files.items()}
    after = dict(before)
    problems = []
    for rel, new in replacements.items():
        e = Elf(new)
        old = before.get(rel)
        if old is None:
            problems.append(f'{rel}: no stock ELF file to replace')
            continue
        if e.flags != old.flags:
            problems.append(f'{rel}: ELF flags {e.flags:#x}, stock {old.flags:#x}')
        if e.fp != old.fp:
            problems.append(f'{rel}: FP ABI {e.fp}, stock {old.fp}')
        after[rel] = e
    known = unresolved(stock_root, before)
    problems += sorted(f'{rel}: {what}' for rel, what in unresolved(stock_root, after) - known)
    return problems


# Where each component's files go: {rootfs path (stock's name, which every symlink and DT_NEEDED
# reaches): path in the component's staged install}. A library keeps stock's file name whatever its
# new version, as the repack keeps every stock inode's name.
INSTALL = {
    'openssl': {'usr/lib/libssl.so.1.1': 'usr/lib/libssl.so.1.1', 'usr/lib/libcrypto.so.1.1': 'usr/lib/libcrypto.so.1.1',
                **{f'usr/lib/engines-1.1/{e}.so': f'usr/lib/engines-1.1/{e}.so' for e in ('afalg', 'capi', 'padlock')}},
    'zlib': {'usr/lib/libz.so.1.2.11': 'usr/lib/libz.so.1.4'},
    'curl': {'usr/lib/libcurl.so.4.7.0': 'usr/lib/libcurl.so.4.8.0'},
    'sqlite': {'usr/lib/libsqlite3.so.0.8.6': 'usr/lib/libsqlite3.so.3.55.0'},
    'libpng': {'usr/lib/libpng12.so.0.37.0': 'usr/lib/libpng12.so.0.59.0'},
    'libjpeg-turbo': {'usr/lib/libjpeg.so.7.0.0': 'usr/lib/libjpeg.so.7.4.0'},
    'ntfs-3g': {'usr/bin/ntfs-3g': 'bin/ntfs-3g', 'usr/lib/libntfs-3g.so.88.0.0': 'usr/lib/libntfs-3g.so.88.0.0'},
    'busybox': {'bin/busybox': 'bin/busybox'},
    'wpa_supplicant': {f'usr/sbin/{n}': f'usr/sbin/{n}' for n in ('wpa_supplicant', 'wpa_cli')} |
                      {'usr/lib/libwpa_client.so': 'usr/lib/libwpa_client.so'},
    'ffmpeg': {'usr/bin/ffmpeg': 'usr/bin/ffmpeg'} |
              {f'usr/lib/{n}': f'usr/lib/{n}' for n in ('libavcodec.so.58.54.100', 'libavdevice.so.58.8.100',
               'libavfilter.so.7.57.100', 'libavformat.so.58.29.100', 'libavresample.so.4.0.0', 'libavutil.so.56.31.100',
               'libswresample.so.3.5.100', 'libswscale.so.5.5.100')},
}


def stripped(src, dst):
    """src without symbols or debug sections, written to dst."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    run(f'{toolchain()}/{TRIPLE}-strip', '--strip-unneeded', '-R', '.comment', '-R', '.note.gnu.build-id', '-R', '.pdr', '-o', dst, src)
    return dst


def replacements(out):
    """{rootfs path: stripped file under out/thirdparty} for every INSTALL entry, and the version of each
    component built for them, those linked in (mbedTLS) or against (libnl) included."""
    files, done = {}, {}
    for name, entries in INSTALL.items():
        stage = build(name, done)
        for path, rel in entries.items():
            files[path] = stripped(stage/rel, out/'thirdparty'/path)
            if str(CACHE).encode() in files[path].read_bytes():
                sys.exit(f'thirdparty: {path} names the build path {CACHE}')
    return files, {name: SOURCES[name][0] for name in done}


def install(p, out, cat, swap_inode, squashfs):
    """The pseudo file p with stock's outdated components swapped for their rebuilds, and the
    manifest's record of them. Stops the build when check_abi finds a problem."""
    files, versions = replacements(out)
    root = out/'stockfs'
    shutil.rmtree(root, ignore_errors=True)
    run('unsquashfs', '-q', '-no-xattrs', '-d', root, squashfs)
    problems = check_abi(root, files)
    if problems:
        sys.exit('thirdparty: the rebuilt libraries would break stock programs:\n' + '\n'.join(problems))
    record = {}
    for path, f in files.items():
        p = swap_inode(p, path.encode(), f)
        record[path] = dict(original_sha256=hashlib.sha256(cat(path)).hexdigest(), sha256=sha256(f))
    shutil.rmtree(root)
    return p, dict(versions=versions, files=record)


def main(argv):
    if argv[:1] == ['build']:
        for name in argv[1:] or list(RECIPES):
            print(name, build(name))
        return 0
    if argv[:1] == ['check'] and len(argv) == 2:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='q2-thirdparty-') as d:
            problems = check_abi(argv[1], replacements(pathlib.Path(d))[0])
        print('\n'.join(problems) or 'ok')
        return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
