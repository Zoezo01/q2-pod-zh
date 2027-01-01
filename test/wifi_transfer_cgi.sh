#!/bin/bash
# Exercise assets/web/q2cgi — the safe Wi-Fi transfer file manager (docs/internals.md#safe-file-
# manager) — under busybox ash with synthetic CGI requests. /mnt/mmc is a tmpfs, so the mount check
# and the filesystem boundary are real. Needs busybox, python3, and that mount:
# - a tmpfs already at /mnt/mmc is used as it is, and emptied, so the suite needs no root itself:
#   `sudo mkdir -p /mnt/mmc && sudo mount -t tmpfs -o uid=$(id -u),gid=$(id -g) tmpfs /mnt/mmc`
#   first, as .github/workflows/firmware.yml does, or a container's `--tmpfs /mnt/mmc`;
# - run as root with none there, it mounts a tmpfs and takes it away again.
# With neither it skips. Under CI (the CI variable, as GitHub sets it) a skip is a failure: a run
# that tested nothing must not pass for one.
# With --fat, /mnt/mmc is a throwaway FAT32 image instead, as a real card is: the whole suite runs
# on it, and so do the 8.3 short-name cases, which only a FAT filesystem can show (a tmpfs has no
# second names, so they are skipped there). The loop mount needs root; in a container, a privileged
# one with bash, busybox and python3:
#   docker run --rm --privileged --network none -v "$PWD:/work:ro" IMAGE bash /work/test/wifi_transfer_cgi.sh --fat
# No network. Every payload is benign (markers under /tmp or the card tmpfs; nothing destructive).
set -u
CGI="$(cd "$(dirname "$0")/.." && pwd)/assets/web/q2cgi"
SH="busybox ash"
skip() { echo "SKIP: $1"; [ -z "${CI:-}" ]; exit; }  # exit 0; 1 under CI
command -v busybox >/dev/null || skip "busybox not found"
if [ "${1:-}" = --fat ]; then
  grep -q ' /mnt/mmc ' /proc/mounts 2>/dev/null && { echo "ERROR: --fat mounts its own image, and /mnt/mmc is already a mount"; exit 2; }
  IMG=$(mktemp /tmp/q2fat.XXXXXX); truncate -s 96M "$IMG"; mkdir -p /mnt/mmc 2>/dev/null
  # Keep both runs and their /tmp fixtures under the runner's uid. Only the mount needs root.
  root=()
  if [ -n "${CI:-}" ] && [ "$EUID" -ne 0 ]; then root=(sudo); fi
  if command -v mkfs.fat >/dev/null; then mkfs.fat -F 32 "$IMG"; else busybox mkdosfs "$IMG"; fi &&
    "${root[@]}" mount -t vfat -o "loop,uid=$EUID,gid=$(id -g)" "$IMG" /mnt/mmc || {
    rm -f "$IMG"; echo "ERROR: cannot make and mount a FAT32 image at /mnt/mmc"; exit 2; }
  trap '"${root[@]}" umount /mnt/mmc; rm -f "$IMG"' EXIT
elif ! grep -q ' /mnt/mmc ' /proc/mounts 2>/dev/null; then
  mkdir -p /mnt/mmc 2>/dev/null
  mount -t tmpfs tmpfs /mnt/mmc 2>/dev/null || skip "nothing is mounted at /mnt/mmc, and a tmpfs can't be (need root)"
  trap 'umount /mnt/mmc 2>/dev/null' EXIT
fi
FS=$(awk '$2=="/mnt/mmc"{t=$3} END{print t}' /proc/mounts)
echo "=== /mnt/mmc is a $FS"
expected=tmpfs
if [ "${1:-}" = --fat ]; then expected=vfat; fi
[ "$FS" = "$expected" ] || { echo "ERROR: the suite empties /mnt/mmc, expected a scratch $expected mount"; exit 2; }
rm -rf /mnt/mmc/* /mnt/mmc/.[!.]* 2>/dev/null
# Reproduce the Q2's applet set: a PATH with ONLY the applets the stock rootfs symlinks to busybox
# (notably NO bare `stat`), so a reliance on a tool the device lacks fails here too.
BB=$(command -v busybox)
DEV=/tmp/devbin; rm -rf "$DEV"; mkdir -p "$DEV"
for a in sh ash sed tr grep awk tail head cat ls date mkdir rm rmdir mv cut printf dd wc sync mountpoint realpath busybox; do ln -sf "$BB" "$DEV/$a"; done
DEVPATH="$DEV"
# The transfer page's own request, as thttpd passes it: Host cut at its ':', the port apart, the page as
# Referer. Every request below sends this unless a case sets TH or TR; PAGE_ENV is it for the env -i calls.
TH=192.168.1.5; TR=http://192.168.1.5:8888/
PAGE_ENV=(HTTP_HOST=192.168.1.5 SERVER_PORT=8888 HTTP_REFERER=http://192.168.1.5:8888/)
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "  PASS: $1"; }
bad() { fail=$((fail+1)); echo "  FAIL: $1"; }

# run <name> <method> <query> <contenttype> <bodyfile|-> -> sets $OUT and $RC
run() {
  local nm=$1 meth=$2 q=$3 ct=$4 bf=$5 len=0 src=/dev/null
  [ "$bf" != "-" ] && { len=$(stat -c %s "$bf"); src=$bf; }
  OUT=$(env -i PATH="$DEVPATH" HTTP_HOST="$TH" SERVER_PORT=8888 HTTP_REFERER="$TR" SCRIPT_NAME="/$nm" REQUEST_METHOD="$meth" \
        QUERY_STRING="$q" CONTENT_TYPE="$ct" CONTENT_LENGTH="$len" \
        $SH "$CGI" < "$src" 2>/dev/null); RC=$?
}
# POST a urlencoded path in the body (realistic for create/delete)
post() { local nm=$1 p=$2; printf 'path=%s' "$p" > /tmp/b.$$; run "$nm" POST '' 'application/x-www-form-urlencoded' /tmp/b.$$; rm -f /tmp/b.$$; }
status() { printf '%s' "$OUT" | sed -n 's/^Status: \([0-9]*\).*/\1/p' | head -1; }
body()   { printf '%s' "$OUT" | awk 'b{print} /^\r?$/{b=1}'; }
refused() { [ "$(status)" = 400 ]; }
leaks() { printf '%s' "$OUT" | grep -q "$1"; }
# mp <file> <boundary> <path field> <file name> <content>: a one-file multipart body (printf escapes apply)
mp() { { printf -- "--$2\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n$3\r\n"
         printf -- "--$2\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"$4\"\r\nContent-Type: application/octet-stream\r\n\r\n$5\r\n--$2--\r\n"; } > "$1"; }
# held <name> <method> <query> <body>: as run, but stdin stays open for 8 s after the body, as the
# client's connection does while it waits for the answer; RC is 124 when the CGI was still reading
# after 4 s. No body sends no CONTENT_LENGTH, as thttpd does for a GET.
held() {
  local cl=(); [ -n "$4" ] && cl=("CONTENT_LENGTH=${#4}")
  OUT=$(timeout 4 env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME="/$1" REQUEST_METHOD="$2" QUERY_STRING="$3" \
        CONTENT_TYPE='application/x-www-form-urlencoded' "${cl[@]}" $SH "$CGI" 2>/dev/null < <(printf '%s' "$4"; sleep 8)); RC=$?
}
# midway <body file> <boundary> <command>: an upload of that body whose last 8 bytes wait until the CGI
# has its work file open, so past its destination checks and reading the file's bytes; then <command>
# runs and the bytes follow. It stands for something made at the destination while an upload is under
# way. Sets OUT and RC as run does; /tmp/midway.ran exists when <command> ran at that point.
midway() {
  local n i cgi fifo=/tmp/midway.fifo
  n=$(stat -c %s "$1"); rm -f /tmp/midway.ran /tmp/midway.out "$fifo" /mnt/mmc/.q2upload/out.* 2>/dev/null
  mkfifo "$fifo"
  env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST QUERY_STRING= \
      CONTENT_TYPE="multipart/form-data; boundary=$2" CONTENT_LENGTH="$n" $SH "$CGI" < "$fifo" > /tmp/midway.out 2>/dev/null &
  cgi=$!
  ( head -c $((n - 8)) "$1"
    for i in $(seq 600); do                            # 30 s: the Q2's busybox under qemu is slow
      ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1 && { eval "$3" > /dev/null; : > /tmp/midway.ran; break; }
      kill -0 "$cgi" 2>/dev/null || break              # it answered before reading the bytes
      sleep 0.05
    done
    tail -c 8 "$1" ) > "$fifo" 2>/dev/null           # a subshell: a CGI that stopped reading ends it, not the suite
  wait "$cgi"; RC=$?
  OUT=$(cat /tmp/midway.out); rm -f "$fifo" /tmp/midway.out
}

echo "=== busybox ash case [[:cntrl:]] support"; busybox ash -c 'case "$(printf a\\tb)" in *[[:cntrl:]]*) echo yes;; *) echo NO;; esac'
rm -rf /tmp/pwned* 2>/dev/null

echo; echo "############ SECURITY: command injection must NOT execute (both POST body and query string, raw and encoded)"
post create 'path=/mnt/mmc/a$(id>/tmp/pwned1)b' ; # note: this double 'path=' is intentional dup test below; real injection:
printf 'path=/mnt/mmc/a$(id>/tmp/pwned1)b' > /tmp/b1; run create POST '' 'application/x-www-form-urlencoded' /tmp/b1
[ -e /tmp/pwned1 ] && bad "POST dollar-paren executed" || ok "POST \$() injection inert"
run create POST 'path=/mnt/mmc/a`id>/tmp/pwned2`b' '' -   # a POST with no body: the path is read from the query
{ [ "$(status)" != 403 ] && [ ! -e /tmp/pwned2 ]; } && ok "query-string backtick injection inert" || bad "query-string backtick ($(status))"
printf 'path=%%2Fmnt%%2Fmmc%%2Fa%%24%%28id%%3E%%2Ftmp%%2Fpwned3%%29b' > /tmp/b3; run create POST '' 'application/x-www-form-urlencoded' /tmp/b3
[ -e /tmp/pwned3 ] && bad "encoded injection executed" || ok "URL-encoded \$() injection inert (decode-then-argv)"

echo; echo "############ SECURITY: traversal / NUL / scope / duplicate-field must be rejected"
run download GET 'path=/mnt/mmc/../../etc/hostname' '' -
{ [ "$(status)" = 400 ] && ! printf '%s' "$OUT" | grep -q "$(cat /etc/hostname)"; } && ok "download ../ rejected, no leak" || bad "download ../ (status $(status))"
run download GET 'path=/mnt/mmc/..%2f..%2fetc%2fhostname' '' -
[ "$(status)" = 400 ] && ok "download encoded ../ rejected" || bad "download encoded ../ ($(status))"
run list GET 'path=/mnt/mmc/../..' '' -; [ "$(status)" = 400 ] && ok "list ../ rejected" || bad "list ../ ($(status))"
post create '/etc/evil' 2>/dev/null; printf 'path=/etc/evil' > /tmp/be; run create POST '' 'application/x-www-form-urlencoded' /tmp/be
[ "$(status)" = 400 ] && ok "non-/mnt/mmc path rejected" || bad "non-card path ($(status))"
run download GET 'path=/mnt/mmc/a%00.txt' '' -; [ "$(status)" = 400 ] && ok "NUL byte rejected" || bad "NUL ($(status))"
printf 'path=/mnt/mmc/ok&path=/etc/evil' > /tmp/bd; run create POST '' 'application/x-www-form-urlencoded' /tmp/bd
[ "$(status)" = 400 ] && ok "duplicate path field rejected" || bad "duplicate path not rejected ($(status))"

echo; echo "############ FUNCTIONAL: create / list / download / delete / upload (confined to /mnt/mmc)"
printf 'path=/mnt/mmc/My Folder' > /tmp/bf; run create POST '' 'application/x-www-form-urlencoded' /tmp/bf
[ -d "/mnt/mmc/My Folder" ] && ok "create 'My Folder' (POST body, literal space)" || bad "create plain folder ($(status))"
run create GET 'path=/mnt/mmc/From+Query' '' -
{ [ "$(status)" = 403 ] && [ ! -e "/mnt/mmc/From Query" ]; } && ok "create by GET refused: a change is a POST from the page" || bad "create via GET ($(status))"
run create POST 'path=/mnt/mmc/From+Query' '' -
[ -d "/mnt/mmc/From Query" ] && ok "create via the query string of a POST (+ = space)" || bad "create via a POST's query ($(status))"
post create '/mnt/mmc/From+Body'
[ -d "/mnt/mmc/From Body" ] && ok "create via a POST body (+ = space)" || bad "create + in a POST body ($(status))"
printf 'path=/mnt/mmc/M%%C3%%BAsica %%26 Caf%%C3%%A9 (2024)' > /tmp/bu; run create POST '' 'application/x-www-form-urlencoded' /tmp/bu
[ -d "/mnt/mmc/Música & Café (2024)" ] && ok "create Unicode+&() folder preserved (not mangled)" || bad "create special folder"

B=/tmp/mp_text; BND=----q2t
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"hello world.txt\"\r\nContent-Type: text/plain\r\n\r\nSYNTHETIC-DATA\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
[ "$(cat "/mnt/mmc/hello world.txt" 2>/dev/null)" = "SYNTHETIC-DATA" ] && ok "upload text 'hello world.txt'" || bad "upload text ($(status); file='$(cat "/mnt/mmc/hello world.txt" 2>/dev/null | head -c40)')"

python3 -c "
bnd=b'----q2b'; content=bytes(range(256))*4 + b'\r\n--not-boundary--' + bytes(range(200))
open('/tmp/expect.bin','wb').write(content)
body=(b'--'+bnd+b'\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/sub\r\n'
      b'--'+bnd+b'\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"clip.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n'+content+b'\r\n--'+bnd+b'--\r\n')
open('/tmp/mp_bin','wb').write(body)"
run upload POST '' 'multipart/form-data; boundary=----q2b' /tmp/mp_bin
cmp -s "/mnt/mmc/sub/clip.bin" /tmp/expect.bin && ok "upload BINARY byte-exact (NUL + CRLF + boundary-like content; nested dir)" || bad "upload binary mismatch (size $(stat -c %s /mnt/mmc/sub/clip.bin 2>/dev/null) vs $(stat -c %s /tmp/expect.bin))"
mp /tmp/mp_deep ----q2d /mnt/mmc/Deep/Album/CD1/ 01.flac SONG; run upload POST '' 'multipart/form-data; boundary=----q2d' /tmp/mp_deep
[ "$(cat /mnt/mmc/Deep/Album/CD1/01.flac 2>/dev/null)" = SONG ] && ok "an upload makes its folder and that folder's parents" || bad "nested upload ($(status))"

# (a) a $()-bearing filename WITHOUT a slash -> stored literally, no execution. Run with cwd /mnt/mmc
#     so that if $(touch pwned4y) DID execute it would drop /mnt/mmc/pwned4y, which we then check for.
B=/tmp/mp_evil; BND=----q2e
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"x\$(touch pwned4y).mp3\"\r\nContent-Type: audio/mpeg\r\n\r\nAUDIOBYTES\r\n--$BND--\r\n"; } > "$B"
L=$(stat -c %s "$B")
OUT=$( cd /mnt/mmc && env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST \
       CONTENT_TYPE="multipart/form-data; boundary=$BND" CONTENT_LENGTH="$L" busybox ash "$CGI" < "$B" 2>/dev/null )
[ -e /mnt/mmc/pwned4y ] && bad "upload filename injection executed" || ok "upload filename \$() injection inert"
[ "$(cat "/mnt/mmc/x\$(touch pwned4y).mp3" 2>/dev/null)" = "AUDIOBYTES" ] && ok "upload stored literal \$()-name file safely (preserved, not executed)" || bad "upload literal-name content wrong"
# (b) a filename with a slash (traversal) -> rejected, nothing written outside
B=/tmp/mp_trav; BND=----q2v
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"../../../tmp/escaped\"\r\nContent-Type: application/octet-stream\r\n\r\nX\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ [ "$(status)" = 400 ] && [ ! -e /tmp/escaped ]; } && ok "upload traversal filename rejected, no escape" || bad "upload traversal filename ($(status), escaped=$([ -e /tmp/escaped ] && echo yes))"

run list GET 'path=/mnt/mmc' '' -
body | python3 -c "import json,sys; d=json.load(sys.stdin); assert isinstance(d,list) and len(d)>=4; ns=[e['name'] for e in d]; assert 'My Folder' in ns and 'hello world.txt' in ns; assert all('ctime' in e for e in d); assert any('size' in e for e in d); print('list ok:',len(d),'entries')" && ok "list valid JSON array with names/ctime/size" || bad "list JSON/fields wrong"

run download GET 'path=/mnt/mmc/hello world.txt' '' -
[ "$(body)" = "SYNTHETIC-DATA" ] && ok "download returns content" || bad "download content"
printf '%s' "$OUT" | grep -qi 'filename="hello world.txt"' && ok "download Content-Disposition" || bad "download header"
[ "$(printf '%s' "$OUT" | sed -n 's/^Content-Length:\([0-9]*\).*/\1/p')" = "$(stat -c %s '/mnt/mmc/hello world.txt')" ] && ok "download Content-Length is the file's size" || bad "download Content-Length"

printf 'path=/mnt/mmc/My Folder' > /tmp/bdel; run delete POST '' 'application/x-www-form-urlencoded' /tmp/bdel
[ -d "/mnt/mmc/My Folder" ] && bad "delete left folder" || ok "delete removed folder"
printf 'path=/mnt/mmc' > /tmp/broot; run delete POST '' 'application/x-www-form-urlencoded' /tmp/broot
[ "$(status)" = 400 ] && ok "delete of card root refused" || bad "delete root ($(status))"

# a boundary containing regex metacharacters (+ .) must still parse (RS escaping)
B=/tmp/mp_meta; BND='x+y.z--Boundary9'
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"meta.txt\"\r\nContent-Type: text/plain\r\n\r\nMETABODY\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
[ "$(cat "/mnt/mmc/meta.txt" 2>/dev/null)" = "METABODY" ] && ok "upload with regex-metachar boundary (+ .) parses" || bad "metachar boundary upload ($(status))"

# a large file must stream byte-exact
python3 -c "
import os
bnd=b'----q2big'; content=os.urandom(300000)
open('/tmp/expect.big','wb').write(content)
body=(b'--'+bnd+b'\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n'
      b'--'+bnd+b'\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"big.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n'+content+b'\r\n--'+bnd+b'--\r\n')
open('/tmp/mp_big','wb').write(body)"
run upload POST '' 'multipart/form-data; boundary=----q2big' /tmp/mp_big
cmp -s "/mnt/mmc/big.bin" /tmp/expect.big && ok "upload 300 KB binary byte-exact (content beyond the 64 KB prefix)" || bad "upload large binary mismatch (size $(busybox stat -c %s /mnt/mmc/big.bin 2>/dev/null) vs 300000)"

echo; echo "############ REGRESSION: list emits directory paths WITH a trailing slash (client contract)"
post create '/mnt/mmc/SubDir'
run list GET 'path=/mnt/mmc/' '' -        # the real client lists the home path WITH a trailing slash
body | python3 -c "import json,sys
d=json.load(sys.stdin); e=[x for x in d if x['name']=='SubDir'][0]
assert 'size' not in e, 'dir must have no size'
assert e['path']=='/mnt/mmc/SubDir/', e['path']
print('dir path ok:', e['path'])" && ok "list dir path has one clean trailing slash" || bad "list dir trailing slash"
# The client builds the create path as <dirpath>+<name>; with the slash that is /mnt/mmc/SubDir/Child
post create '/mnt/mmc/SubDir/Child'
{ [ -d "/mnt/mmc/SubDir/Child" ] && [ ! -e "/mnt/mmc/SubDirChild" ]; } && ok "create inside a subfolder lands there (no mangled top-level sibling)" || bad "subfolder create mangled"

echo; echo "############ LIST VALUES: escaping, and each file's size and time as the file has them"
rm -rf /mnt/mmc/esc; mkdir -p /mnt/mmc/esc/sub
if [ "$FS" = tmpfs ]; then   # FAT refuses " \ and control characters in a name
  printf 'x' > '/mnt/mmc/esc/a "quoted" name'; printf 'xy' > '/mnt/mmc/esc/back\slash'; printf 'xyz' > "/mnt/mmc/esc/tab$(printf '\t')name"
  mkdir '/mnt/mmc/esc/q"dir'; printf 'x' > '/mnt/mmc/esc/q"dir/in.flac'; ln -s gone '/mnt/mmc/esc/q"dir/dangling' 2>/dev/null
fi
printf '%04000d' 0 > /mnt/mmc/esc/plain.flac; touch -d '2024-01-02 03:04:05' /mnt/mmc/esc/plain.flac
run list GET 'path=/mnt/mmc/esc/' '' -
body | python3 -c "import json, os, sys
d = json.load(sys.stdin)
ns = sorted(e['name'] for e in d)
want = ['plain.flac', 'sub'] + (['a \"quoted\" name', 'back\\\\slash', 'q\"dir', 'tabname'] if '$FS' == 'tmpfs' else [])
assert ns == sorted(want), ns
for e in d:
    p = e['path'].rstrip('/')
    if e['name'] == 'tabname': p = p.replace('tabname', 'tab\tname')
    st = os.stat(p)
    assert e['ctime'] == str(int(st.st_mtime)), (e, st.st_mtime)
    assert ('size' in e) == (not os.path.isdir(p)), e
    assert 'size' not in e or e['size'] == str(st.st_size), (e, st.st_size)
print('list values ok')" && ok "list escapes a quote and a backslash, drops a control character, gives each file's size and time" || bad "list values ($(body | head -c 300))"
if [ "$FS" = tmpfs ]; then
  run list GET 'path=/mnt/mmc/esc/q%22dir/' '' -
  body | python3 -c "import json, os, sys
d = {e['name']: e for e in json.load(sys.stdin)}
assert d['in.flac']['path'] == '/mnt/mmc/esc/q\"dir/in.flac', d
p = '/mnt/mmc/esc/q\"dir/dangling'
if os.path.islink(p): assert d['dangling']['ctime'] == '0' and d['dangling']['size'] == str(os.lstat(p).st_size), d
print('quoted folder ok')" && ok "list escapes a quoted folder's name in each path, and gives a dangling link time 0 and its own size" || bad "list quoted folder ($(body | head -c 300))"
fi
rm -rf /mnt/mmc/esc

echo; echo "############ SECURITY: a card-root delete (trailing slash / dot / double slash) must NOT wipe the card"
printf keep > /mnt/mmc/keepme
post delete '/mnt/mmc/'
{ [ "$(status)" = 400 ] && [ -e /mnt/mmc/keepme ]; } && ok "delete '/mnt/mmc/' refused, card intact" || bad "delete trailing-slash root ($(status), keepme=$([ -e /mnt/mmc/keepme ] && echo yes))"
post delete '/mnt/mmc//'
{ [ "$(status)" = 400 ] && [ -e /mnt/mmc/keepme ]; } && ok "delete '/mnt/mmc//' refused, card intact" || bad "delete double-slash root ($(status))"
post delete '/mnt/mmc/.'
{ [ "$(status)" = 400 ] && [ -e /mnt/mmc/keepme ]; } && ok "delete '/mnt/mmc/.' refused, card intact" || bad "delete dot root ($(status))"

echo; echo "############ PRIVACY: hidden files are not listed and not directly reachable"
printf 'SECRETKEY' > /mnt/mmc/.scrobble.ini; mkdir -p /mnt/mmc/.spotify
run list GET 'path=/mnt/mmc' '' -
body | python3 -c "import json,sys
ns=[e['name'] for e in json.load(sys.stdin)]
assert '.scrobble.ini' not in ns and '.spotify' not in ns, ns
print('hidden not listed ok')" && ok "dotfiles (.scrobble.ini/.spotify) absent from listing" || bad "dotfiles listed"
run download GET 'path=/mnt/mmc/.scrobble.ini' '' -
{ [ "$(status)" = 400 ] && ! printf '%s' "$OUT" | grep -q SECRETKEY; } && ok "direct download of .scrobble.ini refused, no key leak" || bad "dotfile download ($(status))"
run list GET 'path=/mnt/mmc/.spotify' '' -
[ "$(status)" = 400 ] && ok "direct list of .spotify refused" || bad "dotfile list ($(status))"
post delete '/mnt/mmc/.scrobble.ini'
{ [ "$(status)" = 400 ] && [ -e /mnt/mmc/.scrobble.ini ]; } && ok "direct delete of .scrobble.ini refused" || bad "dotfile delete ($(status))"

echo; echo "############ PARITY: System Volume Information is hidden (as stock does)"
mkdir -p "/mnt/mmc/System Volume Information"
run list GET 'path=/mnt/mmc' '' -
body | python3 -c "import json,sys
ns=[e['name'] for e in json.load(sys.stdin)]
assert 'System Volume Information' not in ns, ns
print('svi hidden ok')" && ok "System Volume Information hidden from listing" || bad "SVI listed"

echo; echo "############ DoS: upload CONTENT_LENGTH must be a positive integer (no unbounded head -c)"
B=/tmp/mp_cl; BND=----q2cl
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"cl.txt\"\r\nContent-Type: text/plain\r\n\r\nX\r\n--$BND--\r\n"; } > "$B"
clbad=0
for badlen in -1 abc ""; do
  O=$(env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST \
      CONTENT_TYPE="multipart/form-data; boundary=$BND" CONTENT_LENGTH="$badlen" \
      busybox ash "$CGI" < "$B" 2>/dev/null)
  st=$(printf '%s' "$O" | sed -n 's/^Status: \([0-9]*\).*/\1/p' | head -1)
  [ "$st" = 400 ] || { bad "upload CONTENT_LENGTH='$badlen' not rejected (status '$st')"; clbad=1; }
done
[ "$clbad" = 0 ] && ok "upload rejects negative / non-numeric / empty CONTENT_LENGTH"

echo; echo "############ ROBUST: a crafted body with two file parts writes only the first file"
# The upload is streamed, so what follows the first file's headers is that file, up to the closing
# boundary: a second part is bytes of the first file, never a second file.
B=/tmp/mp_two; BND=----q2two
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"one.txt\"\r\nContent-Type: text/plain\r\n\r\nAAA\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"two.txt\"\r\nContent-Type: text/plain\r\n\r\nBBB\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
[ ! -e /mnt/mmc/two.txt ] && ok "two-file-part upload writes no second file" || bad "two-part upload wrote two.txt ($(status))"
rm -f /mnt/mmc/one.txt

echo; echo "############ NOT THERE: an empty folder, what is gone since the page listed it, and a name that is taken"
rm -rf /mnt/mmc/Gone; mkdir -p /mnt/mmc/Gone/Empty; printf 'SONG' > /mnt/mmc/Gone/song.flac
run list GET 'path=/mnt/mmc/Gone/Empty' '' -
[ "$(body)" = '[]' ] && ok "an empty folder lists no entry" || bad "empty folder list ($(status), $(body | head -c 200))"
run list GET 'path=/mnt/mmc/Gone/Missing' '' -
{ [ "$(status)" = 404 ] && [ "$(body)" != '[]' ]; } && ok "list of a folder that is gone is not found, not an empty folder" || bad "missing folder list ($(status), $(body | head -c 200))"
run list GET 'path=/mnt/mmc/Gone/song.flac' '' -
[ "$(status)" = 404 ] && ok "list of a file is not found" || bad "file list ($(status))"
for p in Missing.flac Empty; do
  run download GET "path=/mnt/mmc/Gone/$p" '' -
  { [ "$(status)" = 404 ] && ! leaks attachment; } && ok "download of $p is not found, no file offered" || bad "download of $p ($(status))"
done
post create /mnt/mmc/Gone/song.flac
{ [ "$(status)" = 500 ] && [ "$(cat /mnt/mmc/Gone/song.flac)" = SONG ]; } && ok "New Folder where a file has the name fails, the file stays" || bad "create over a file ($(status))"
post create /mnt/mmc/Gone/New
{ [ -z "$(status)" ] && [ "$(body)" = '{}' ] && [ -d /mnt/mmc/Gone/New ]; } && ok "New Folder answers the page once the folder is there" || bad "create's answer ($(status), $(body | head -c 200))"
post delete /mnt/mmc/Gone/song.flac
{ [ -z "$(status)" ] && [ "$(body)" = '{}' ] && [ ! -e /mnt/mmc/Gone/song.flac ]; } && ok "delete answers the page once the file is gone" || bad "delete's answer ($(status), $(body | head -c 200))"

echo; echo "############ ROBUST: an upload's fields before the file: one path, no more and no less, and 64 KB of them at most"
B=/tmp/mp_pp; BND=----q2pp
part() { printf -- "--$BND\r\nContent-Disposition: form-data; $1\r\n$2\r\n$3\r\n"; }
{ part 'name="path"' '' /mnt/mmc/Gone/First; part 'name="path"' '' /mnt/mmc/Gone/Second; part 'name="files[]"; filename="up.txt"' '' X; printf -- "--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ refused && [ ! -e /mnt/mmc/Gone/First ] && [ ! -e /mnt/mmc/Gone/Second ]; } && ok "an upload that names two folders is refused, neither made" || bad "two path fields ($(status), $(ls /mnt/mmc/Gone))"
{ part 'name="files[]"; filename="nowhere.txt"' '' X; printf -- "--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ refused && [ ! -e /mnt/mmc/nowhere.txt ]; } && ok "an upload that names no folder is refused, nothing on the card's root" || bad "no path field ($(status))"
for n in 8 10; do                                      # header lines of 7,009 bytes
  long=$(for i in $(seq $n); do printf 'X-Long: '; head -c 6999 /dev/zero | tr '\0' a; printf '\\r\\n'; done)
  { part 'name="path"' '' /mnt/mmc/Gone; part "name=\"files[]\"; filename=\"head$n.txt\"" "$long" X; printf -- "--$BND--\r\n"; } > "$B"
  run upload POST '' "multipart/form-data; boundary=$BND" "$B"
done
{ [ "$(cat /mnt/mmc/Gone/head8.txt 2>/dev/null)" = X ] && refused && [ ! -e /mnt/mmc/Gone/head10.txt ]; } && ok "headers of 56 KB pass, of 70 KB are refused and write nothing" || bad "long headers ($(status), $(ls /mnt/mmc/Gone))"

echo; echo "############ UPLOAD LEFTOVERS: the next upload removes a killed one's work file, never a running one's"
mkdir -p /mnt/mmc/.q2upload; printf 'half' | tee /mnt/mmc/.q2upload/out.4194305 > /mnt/mmc/.q2upload/out.1   # no pid is that high; 1 always runs
mp "$B" "$BND" /mnt/mmc/Gone next.txt hello
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ [ "$(cat /mnt/mmc/Gone/next.txt)" = hello ] && [ "$(ls /mnt/mmc/.q2upload)" = out.1 ]; } && ok "the dead upload's file is gone, the live one's stays" || bad "work files left ($(status), $(ls /mnt/mmc/.q2upload))"
rm -rf /mnt/mmc/Gone /mnt/mmc/.q2upload

echo; echo "############ SYMLINK: no op may follow a symlink off the card (NTFS / reformatted card)"
mkdir -p /tmp/offcard; printf SECRET > /tmp/offcard/secret
ln -sf /etc /mnt/mmc/evil 2>/dev/null
ln -sf /tmp/offcard /mnt/mmc/elink 2>/dev/null
if [ -L /mnt/mmc/evil ]; then
  run list GET 'path=/mnt/mmc/evil' '' -
  [ "$(status)" = 400 ] && ok "list via off-card symlink refused" || bad "symlink list ($(status))"
  run download GET 'path=/mnt/mmc/evil/hostname' '' -
  { [ "$(status)" = 400 ] && ! printf '%s' "$OUT" | grep -q "$(cat /etc/hostname)"; } && ok "download through off-card symlink refused, no leak" || bad "symlink download ($(status))"
  post delete '/mnt/mmc/evil/zzz_nonexistent'      # confine resolves the existing parent (/etc) and refuses before rm
  [ "$(status)" = 400 ] && ok "delete through off-card symlink refused (no rm off-card)" || bad "symlink delete ($(status))"
  post create '/mnt/mmc/elink/plantdir'
  { [ "$(status)" = 400 ] && [ ! -e /tmp/offcard/plantdir ]; } && ok "create through off-card symlink refused (nothing created off-card)" || bad "symlink create ($(status))"
  B=/tmp/mp_sl; BND=----q2sl
  { printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/elink\r\n"
    printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"planted.mp3\"\r\nContent-Type: audio/mpeg\r\n\r\nX\r\n--$BND--\r\n"; } > "$B"
  run upload POST '' "multipart/form-data; boundary=$BND" "$B"
  { [ "$(status)" = 400 ] && [ ! -e /tmp/offcard/planted.mp3 ]; } && ok "upload through off-card symlink refused, nothing written off-card" || bad "symlink upload ($(status))"
  [ "$(cat /tmp/offcard/secret)" = SECRET ] && ok "off-card data untouched by all symlink ops" || bad "off-card data changed!"
  rm -f /mnt/mmc/evil /mnt/mmc/elink
else
  echo "  SKIP: this filesystem did not allow creating a symlink (cannot exercise confine here)"
fi
rm -rf /tmp/offcard

echo; echo "############ SYMLINK: nor to a hidden entry elsewhere on the card"
# hidden() holds a component against the dot-entries of its own folder, so a link in ANOTHER folder
# to a hidden one passed: through it the folder was listed, its files read, a file put in it and
# its contents deleted. confine() now makes the same test of the place a link leads to.
rm -rf /mnt/mmc/.spotify /mnt/mmc/Links /mnt/mmc/Plain
mkdir -p /mnt/mmc/.spotify/cache /mnt/mmc/Links /mnt/mmc/Plain
printf 'SECRETKEY' > /mnt/mmc/.scrobble.ini; printf 'plain' > /mnt/mmc/Plain/plain.txt
printf 'LAUNCHER' > /mnt/mmc/.spotify/run; printf 'LOGIN' > /mnt/mmc/.spotify/cache/credentials.json
ln -s /mnt/mmc/.spotify /mnt/mmc/Links/peek 2>/dev/null       # absolute, to a hidden folder
ln -s ../.scrobble.ini /mnt/mmc/Links/key.txt 2>/dev/null     # relative, to a hidden file
ln -s /mnt/mmc/Links/peek /mnt/mmc/Plain/chain 2>/dev/null    # a link to the first link
ln -s .spotify /mnt/mmc/beside 2>/dev/null                    # in the hidden folder's own folder
ln -s /mnt/mmc/Plain /mnt/mmc/Links/shortcut 2>/dev/null      # to an ordinary folder
if [ -L /mnt/mmc/Links/peek ]; then
  run list GET 'path=/mnt/mmc/Links/peek' '' -
  { refused && ! leaks cache; } && ok "list through a link to a hidden folder refused" || bad "hidden-link list ($(status))"
  run download GET 'path=/mnt/mmc/Links/peek/cache/credentials.json' '' -
  { refused && ! leaks LOGIN; } && ok "download through it refused, no leak" || bad "hidden-link download ($(status))"
  run download GET 'path=/mnt/mmc/Links/key.txt' '' -
  { refused && ! leaks SECRETKEY; } && ok "download of a link to a hidden file refused, no leak" || bad "hidden-file link download ($(status))"
  run list GET 'path=/mnt/mmc/Plain/chain' '' -
  { refused && ! leaks cache; } && ok "a link to that link refused" || bad "hidden-link chain ($(status))"
  post create '/mnt/mmc/Links/peek/planted'
  { refused && [ ! -e /mnt/mmc/.spotify/planted ]; } && ok "create through it refused, nothing made" || bad "hidden-link create ($(status))"
  mp /tmp/mp_hl ----q2hl /mnt/mmc/Links/peek run ATTACKER
  run upload POST '' 'multipart/form-data; boundary=----q2hl' /tmp/mp_hl
  { refused && [ "$(cat /mnt/mmc/.spotify/run)" = LAUNCHER ]; } && ok "upload through it refused, the launcher untouched" || bad "hidden-link upload ($(status), run='$(cat /mnt/mmc/.spotify/run)')"
  post delete '/mnt/mmc/Links/peek/cache'
  { refused && [ -f /mnt/mmc/.spotify/cache/credentials.json ]; } && ok "delete through it refused, nothing deleted" || bad "hidden-link delete ($(status))"
  run list GET 'path=/mnt/mmc/beside' '' -
  { refused && ! leaks cache; } && ok "a link beside the hidden folder refused" || bad "hidden-link beside ($(status))"
  run download GET 'path=/mnt/mmc/Links/shortcut/plain.txt' '' -
  [ "$(body)" = plain ] && ok "a link to an ordinary folder on the card still works" || bad "ordinary link ($(status))"
else
  echo "  SKIP: this filesystem did not allow creating a symlink: these 9 cases need one"
fi
rm -rf /mnt/mmc/Links /mnt/mmc/Plain /mnt/mmc/beside

echo; echo "############ HARD LINK: a hidden file's second name in another folder cannot change the hidden file"
# A card with hard links (NTFS) can hold a hidden file under an ordinary name in another folder.
# That name is left to work as the ordinary file its owner made it: the page cannot make such a
# link, and telling one from any other file would take a walk of the whole card at every request.
# What has to hold is that the hidden file cannot be changed or removed through it: an upload
# renames a new file over the name and a delete unlinks the name, and neither touches the file.
mkdir -p /mnt/mmc/HardLinks; printf 'SECRETKEY' > /mnt/mmc/.scrobble.ini
if ln /mnt/mmc/.scrobble.ini /mnt/mmc/HardLinks/key.txt 2>/dev/null; then
  mp /tmp/mp_hd ----q2hd /mnt/mmc/HardLinks key.txt ATTACKER
  run upload POST '' 'multipart/form-data; boundary=----q2hd' /tmp/mp_hd
  { [ "$(cat /mnt/mmc/.scrobble.ini)" = SECRETKEY ] && [ "$(cat /mnt/mmc/HardLinks/key.txt)" = ATTACKER ]; } && ok "upload over a hard link to a hidden file replaces the name, the hidden file untouched" || bad "hard-link upload ($(status), .scrobble.ini='$(cat /mnt/mmc/.scrobble.ini 2>/dev/null)')"
  ln -f /mnt/mmc/.scrobble.ini /mnt/mmc/HardLinks/key.txt
  post delete '/mnt/mmc/HardLinks/key.txt'
  { [ ! -e /mnt/mmc/HardLinks/key.txt ] && [ "$(cat /mnt/mmc/.scrobble.ini 2>/dev/null)" = SECRETKEY ]; } && ok "delete of a hard link to a hidden file removes the name, the hidden file stays" || bad "hard-link delete ($(status), .scrobble.ini='$(cat /mnt/mmc/.scrobble.ini 2>/dev/null)')"
else
  echo "  SKIP: this filesystem has no hard links: these 2 cases need one"
fi
rm -rf /mnt/mmc/HardLinks

echo; echo "############ PRIVACY+: upload must not create a hidden (leading-dot) file nor clobber a dir"
printf 'OLD' > /mnt/mmc/.scrobble.ini        # known value; the earlier direct-delete was refused so it persists
B=/tmp/mp_dot; BND=----q2dot
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\".scrobble.ini\"\r\nContent-Type: text/plain\r\n\r\nATTACKER\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ [ "$(status)" = 400 ] && [ "$(cat /mnt/mmc/.scrobble.ini)" = OLD ]; } && ok "upload of a leading-dot filename refused (.scrobble.ini not overwritten)" || bad "upload dotfile overwrite ($(status), now='$(cat /mnt/mmc/.scrobble.ini 2>/dev/null)')"
mkdir -p "/mnt/mmc/ClashDir"
B=/tmp/mp_cd; BND=----q2cd
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"ClashDir\"\r\nContent-Type: application/octet-stream\r\n\r\nX\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ [ "$(status)" = 400 ] && [ -d /mnt/mmc/ClashDir ]; } && ok "upload onto an existing directory name refused" || bad "upload dir-clash ($(status))"

echo; echo "############ UPLOAD UNDER WAY: what is made at its name meanwhile"
# An upload lasts as long as its client likes, so its destination is checked before the bytes and again
# just before the rename. These make something at that name in between. A hidden entry's second name is,
# on FAT, the short name a new dot-entry answers to (the FAT section's cases); here a link in the hidden
# entry's own folder stands in for it, which hidden() refuses the same way.
rm -rf /mnt/mmc/Arrived* /mnt/mmc/.arrived
if [ "$FS" != vfat ]; then
  printf 'KEEP' > /mnt/mmc/.arrived
  mp /tmp/mp_w1 ----q2w1 /mnt/mmc/ Arrived.txt ATTACKER
  midway /tmp/mp_w1 ----q2w1 'ln /mnt/mmc/.arrived /mnt/mmc/Arrived.txt'
  { [ -e /tmp/midway.ran ] && refused && ! ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1; } && ok "a hidden file's second name made during an upload: refused, no work file left" || bad "second name made during an upload ($(status), .arrived='$(cat /mnt/mmc/.arrived 2>/dev/null)')"
  rm -rf /mnt/mmc/Arrived* /mnt/mmc/.arrived
else
  echo "  SKIP: FAT has no links, so this 1 case is made with short names in the FAT section"
fi
mp /tmp/mp_w3 ----q2w3 /mnt/mmc/ Arrived.d ATTACKER
midway /tmp/mp_w3 ----q2w3 'mkdir /mnt/mmc/Arrived.d'
{ [ -e /tmp/midway.ran ] && refused && [ -d /mnt/mmc/Arrived.d ] && [ -z "$(ls -A /mnt/mmc/Arrived.d)" ] && ! ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1; } && ok "an ordinary folder made at an upload's name during it: refused, nothing put in it" || bad "folder made during an upload ($(status), in it: '$(ls -A /mnt/mmc/Arrived.d 2>/dev/null)')"
mp /tmp/mp_w4 ----q2w4 /mnt/mmc/ Arrived.txt UPLOADED
midway /tmp/mp_w4 ----q2w4 'printf EARLIER > /mnt/mmc/Arrived.txt'
{ [ -e /tmp/midway.ran ] && ! refused && leaks '"files"' && [ "$(cat /mnt/mmc/Arrived.txt)" = UPLOADED ]; } && ok "an ordinary file made at an upload's name during it is replaced, as an upload replaces any" || bad "ordinary file made during an upload ($(status), now='$(cat /mnt/mmc/Arrived.txt 2>/dev/null)')"
rm -rf /mnt/mmc/Arrived*

echo; echo "############ THE PAGE'S CLOSE: an upload whose server has ended starts no write"
# A shell in thttpd's place starts the upload and ends, and only then the request comes.
mp /tmp/mp_c1 ----q2c1 /mnt/mmc/ Late.txt LATE; mkfifo /tmp/late.fifo
env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST CONTENT_TYPE='multipart/form-data; boundary=----q2c1' \
  CONTENT_LENGTH="$(stat -c %s /tmp/mp_c1)" $SH -c "$SH \"\$0\" < /tmp/late.fifo > /tmp/late.out 2>/dev/null & busybox sleep 1" "$CGI" &
exec 7> /tmp/late.fifo; wait $!; cat /tmp/mp_c1 >&7; exec 7>&-
for i in $(seq 100); do [ -s /tmp/late.out ] && break; sleep 0.05; done; OUT=$(cat /tmp/late.out)
[ "$(status)" = 503 ] && [ ! -e /mnt/mmc/Late.txt ] && ! ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1 && ok "503, no file and no work file" || bad "started without its server ($(status)): $(ls -A /mnt/mmc)"
rm -f /tmp/late.fifo /tmp/late.out
# thttpd closed the reply pipe while the upload was a byte short. Even the failed reply must leave no work file.
# Close the reader before ash starts. subprocess restores SIGPIPE even when the runner ignores it.
python3 -c '
import os, subprocess, sys
reader, writer = os.pipe()
os.close(reader)
rc = subprocess.call(sys.argv[1:], stdout=writer, stderr=subprocess.DEVNULL)
if rc != 1: sys.exit(f"expected exit 1 on a closed pipe, got {rc}")
' env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST CONTENT_TYPE='multipart/form-data; boundary=----q2c1' \
  CONTENT_LENGTH="$(($(stat -c %s /tmp/mp_c1) + 1))" $SH "$CGI" < /tmp/mp_c1 &&
  [ ! -e /mnt/mmc/Late.txt ] && ! ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1 && ok "closed reply pipe, no work file" || bad "cleanup after the reply pipe closed"

echo; echo "############ UPLOAD FLUSH: the file is on the card before it replaces another"
# dd as on a card that answers an fsync with an error: the cut is made, the status is dd's own for that.
# sync prints what it finds on the card, ahead of the answer if it runs ahead of it
printf 'old song' > /mnt/mmc/keep.flac; mp /tmp/bsync SY /mnt/mmc keep.flac 'new song'
synced() { OUT=$(env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST CONTENT_TYPE='multipart/form-data; boundary=SY' \
  CONTENT_LENGTH="$(stat -c %s /tmp/bsync)" $SH -c "dd() { command dd \"\$@\" || return; case \" \$* \" in *' conv=fsync '*) return $1;; esac; }
    sync() { echo \"synced \$(cat /mnt/mmc/keep.flac), \$(ls /mnt/mmc/.q2upload | wc -l) work files\"; }; . \"\$0\"" "$CGI" < /tmp/bsync 2>/dev/null); }
synced 1; [ "$(status)" = 500 ] && [ "$(cat /mnt/mmc/keep.flac)" = 'old song' ] && ok "a card that can't flush the upload keeps the old file (500)" || bad "flush failed ($(status)): $(cat /mnt/mmc/keep.flac)"
[ -z "$(ls /mnt/mmc/.q2upload)" ] && ok "and no work file is left" || bad "work file left: $(ls /mnt/mmc/.q2upload)"
synced 0; [ -z "$(status)" ] && body | grep -q '"name":"keep.flac"' && [ "$(cat /mnt/mmc/keep.flac)" = 'new song' ] && ok "one that can replaces it" || bad "flush worked ($(status)): $(cat /mnt/mmc/keep.flac)"
[ "${OUT%%$'\n'*}" = 'synced new song, 0 work files' ] && ok "and the rename is flushed before the page is answered" || bad "rename not flushed first: $OUT"
if [ "$FS" = vfat ]; then
  # A power cut: a copy of the image has only what was written to the card by then.
  cut_after() {
    rm -rf /mnt/mmc/Cut; mkdir /mnt/mmc/Cut; printf 'old song' > /mnt/mmc/Cut/old.flac; sync; CUT=
    for f in Cut/old.flac Cut/New/new.flac; do
      mp /tmp/bsync SY "/mnt/mmc/${f%/*}" "${f##*/}" 'new song'
      env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/upload REQUEST_METHOD=POST CONTENT_TYPE='multipart/form-data; boundary=SY' \
        CONTENT_LENGTH="$(stat -c %s /tmp/bsync)" $SH "$CGI" < /tmp/bsync > /dev/null 2>&1
    done
    cp "$IMG" /tmp/q2cut.img; mkdir -p /tmp/q2cut; "${root[@]}" mount -t vfat -o loop,ro /tmp/q2cut.img /tmp/q2cut || return
    for f in Cut/old.flac Cut/New/new.flac; do CUT="$CUT[$(cat "/tmp/q2cut/$f" 2>/dev/null | tr -d '\0')]"; done
    CUT="$CUT $(ls /tmp/q2cut/.q2upload | wc -l)"; "${root[@]}" umount /tmp/q2cut; rm -rf /tmp/q2cut /tmp/q2cut.img /mnt/mmc/Cut
  }
  cut_after; [ "$CUT" = '[new song][new song] 0' ] && ok "power lost after the answer leaves both files whole" || bad "power cut left: $CUT"
fi
rm -f /mnt/mmc/keep.flac /tmp/bsync

echo; echo "############ PATH ROBUSTNESS: sibling-prefix, double-encoding, mid-name dot"
post create '/mnt/mmcEVIL'
{ [ "$(status)" = 400 ] && [ ! -e /mnt/mmcEVIL ]; } && ok "sibling-prefix /mnt/mmcEVIL rejected" || bad "sibling-prefix ($(status))"
post create '/mnt/mmc/%252e%252e'
[ -d "/mnt/mmc/%2e%2e" ] && ok "double-encoded dots stay literal, no traversal" || bad "double-encoding (dir not literal)"
post create '/mnt/mmc/2024.Album'
[ -d "/mnt/mmc/2024.Album" ] && ok "mid-name dot folder created (no dot-rule false positive)" || bad "mid-name dot wrongly rejected"

echo; echo "############ MULTIPART EDGES: zero-byte, content ending in the boundary token, quoted boundary"
B=/tmp/mp_zero; BND=----q2z
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"zero.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=$BND" "$B"
{ [ -f /mnt/mmc/zero.bin ] && [ ! -s /mnt/mmc/zero.bin ]; } && ok "zero-byte upload stored as an empty file" || bad "zero-byte upload ($(status))"
python3 -c "
bnd=b'----q2end'; content=b'AUDIO--'+bnd        # content literally ENDS with the boundary token
open('/tmp/expect.end','wb').write(content)
body=(b'--'+bnd+b'\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n'
      b'--'+bnd+b'\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"ends.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n'+content+b'\r\n--'+bnd+b'--\r\n')
open('/tmp/mp_end','wb').write(body)"
run upload POST '' 'multipart/form-data; boundary=----q2end' /tmp/mp_end
cmp -s /mnt/mmc/ends.bin /tmp/expect.end && ok "content ending in the boundary token is byte-exact" || bad "content-ends-in-boundary mismatch"
B=/tmp/mp_q; BND=----q2quoted
{ printf -- "--$BND\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n"
  printf -- "--$BND\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"q.txt\"\r\nContent-Type: text/plain\r\n\r\nQBODY\r\n--$BND--\r\n"; } > "$B"
run upload POST '' "multipart/form-data; boundary=\"$BND\"" "$B"
[ "$(cat /mnt/mmc/q.txt 2>/dev/null)" = QBODY ] && ok "quoted boundary accepted (RFC-legal)" || bad "quoted boundary ($(status))"

echo; echo "############ USB STORAGE: a computer has the card, still mounted here"
# The gadget's LUN names the card's partition from the cable going in to the eject, and its state is configured with
# a computer. /tmp/usb.on holds both for the script's cat. $1 is when a computer comes, before the request (now), as its
# first line is read (headers) or as its last byte is (late), or what is there instead. /tmp/usb.wrote: head ran.
rm -rf /tmp/usb.on /mnt/mmc/Usb*; mkdir /mnt/mmc/Usb; printf 'KEEP' > /mnt/mmc/Usb/a.flac
HOST='configured /dev/mmcblk4p1'
usb() { # usb <now|headers|late|never|charger|dac|ejected> <name> <content type> <body file>
  rm -f /tmp/usb.on /tmp/usb.wrote
  case $1 in now) echo "$HOST";; charger) echo 'default /dev/mmcblk4p1';; dac|ejected) echo 'configured ';; esac > /tmp/usb.on
  OUT=$(env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME="/$2" REQUEST_METHOD=POST CONTENT_TYPE="$3" CONTENT_LENGTH="$(stat -c %s "$4")" \
    $SH -c "cat() { case \$1 in */udc/*/state) cut -d' ' -f1 /tmp/usb.on;; */lun.0/file) cut -d' ' -f2 /tmp/usb.on;; *) command cat \"\$@\";; esac; }
      wc() { [ $1 = headers ] && echo '$HOST' > /tmp/usb.on; command wc \"\$@\"; }
      head() { : > /tmp/usb.wrote; command head \"\$@\" || return; [ $1 = late ] && echo '$HOST' > /tmp/usb.on; return 0; }; . \"\$0\"" "$CGI" < "$4" 2>/dev/null); }
FORM=application/x-www-form-urlencoded; MP='multipart/form-data; boundary=USB'
printf 'path=/mnt/mmc/UsbNew' > /tmp/busb1; printf 'path=/mnt/mmc/Usb' > /tmp/busb2; mp /tmp/busb3 USB /mnt/mmc/Usb a.flac 'NEW'
left() { ls /mnt/mmc/.q2upload/out.* 2>/dev/null; }
usb now create "$FORM" /tmp/busb1; { [ "$(status)" = 507 ] && [ ! -e /mnt/mmc/UsbNew ]; } && ok "New Folder refused (507)" || bad "create under USB storage ($(status))"
usb now delete "$FORM" /tmp/busb2; { [ "$(status)" = 507 ] && [ -e /mnt/mmc/Usb/a.flac ]; } && ok "Delete refused, the folder stays" || bad "delete under USB storage ($(status))"
usb now upload "$MP" /tmp/busb3; { [ "$(status)" = 507 ] && [ "$(cat /mnt/mmc/Usb/a.flac)" = KEEP ] && [ -z "$(left)" ]; } && ok "an upload refused before its first byte is written" || bad "upload under USB storage ($(status), $(left))"
mp /tmp/busb4 USB /mnt/mmc/UsbNew b.flac 'NEW'
usb headers upload "$MP" /tmp/busb4; { [ "$(status)" = 507 ] && [ ! -e /tmp/usb.wrote ] && [ ! -e /mnt/mmc/UsbNew ] && [ -z "$(left)" ]; } && ok "one still sending its headers as the cable goes in writes nothing" || bad "upload with late headers under USB storage ($(status), $(left))"
usb late upload "$MP" /tmp/busb3; { [ "$(status)" = 507 ] && [ "$(cat /mnt/mmc/Usb/a.flac)" = KEEP ] && [ -z "$(left)" ]; } && ok "one that ends after the cable went in replaces nothing" || bad "upload ending under USB storage ($(status), $(left))"
usb never upload "$MP" /tmp/busb3; { [ -z "$(status)" ] && [ "$(cat /mnt/mmc/Usb/a.flac)" = NEW ]; } && ok "the same upload with no computer goes in" || bad "upload without USB storage ($(status))"
for how in never charger dac ejected; do
  rm -rf /mnt/mmc/UsbNew; usb $how create "$FORM" /tmp/busb1
  [ -d /mnt/mmc/UsbNew ] && ok "and so does New Folder (USB: $how)" || bad "create with USB $how ($(status))"
done
# The one under way as USB mode opens: ringnav_usbmode's killall ends its head, as this does. cat passes over a
# process that has ended since the shell listed them; awk would stop there.
midway /tmp/busb3 USB 'kill $(cat /proc/[0-9]*/stat 2>/dev/null | awk -v p="$cgi" "\$4 == p { print \$1 }")'
{ [ -e /tmp/midway.ran ] && [ "$(status)" = 507 ] && [ -z "$(left)" ] && [ "$(cat /mnt/mmc/Usb/a.flac)" = NEW ]; } && ok "an upload whose head is ended answers 507, leaves no work file and the old file as it was" || bad "upload ended by USB storage ($(status), $(left))"
rm -rf /tmp/usb.* /tmp/busb? /mnt/mmc/Usb*

echo; echo "############ REQUEST BODY: exactly CONTENT_LENGTH bytes, never to end-of-file"
# thttpd gives a CGI the client's socket as stdin unless it already holds part of the body, and the
# socket stays open until the answer: a CGI that reads to end-of-file never answers.
held create POST '' 'path=/mnt/mmc/HeldPost'
{ [ "$RC" != 124 ] && [ -d /mnt/mmc/HeldPost ]; } && ok "POST create answers while the connection stays open" || bad "POST create waited for end-of-file (rc $RC)"
held create GET 'path=/mnt/mmc/HeldGet' ''
{ [ "$RC" != 124 ] && [ "$(status)" = 403 ] && [ ! -e /mnt/mmc/HeldGet ]; } && ok "GET create (no body, no CONTENT_LENGTH) is refused at once while the connection stays open" || bad "GET create (rc $RC, $(status))"
held create POST 'path=/mnt/mmc/HeldQuery' ''
{ [ "$RC" != 124 ] && [ -d /mnt/mmc/HeldQuery ]; } && ok "POST create with its path in the query (no body, no CONTENT_LENGTH) answers while the connection stays open" || bad "bodyless POST create (rc $RC, $(status))"
held delete POST '' 'path=/mnt/mmc/HeldPost'
{ [ "$RC" != 124 ] && [ ! -e /mnt/mmc/HeldPost ]; } && ok "POST delete answers while the connection stays open" || bad "POST delete waited for end-of-file (rc $RC)"
printf 'path=/mnt/mmc/CutHereNOT-THE-BODY' > /tmp/bcut      # CONTENT_LENGTH covers "path=/mnt/mmc/CutHere" only
OUT=$(env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/create REQUEST_METHOD=POST CONTENT_TYPE='application/x-www-form-urlencoded' CONTENT_LENGTH=21 $SH "$CGI" < /tmp/bcut 2>/dev/null)
{ [ -d /mnt/mmc/CutHere ] && [ ! -e /mnt/mmc/CutHereNOT-THE-BODY ]; } && ok "bytes past CONTENT_LENGTH are not read as the body" || bad "the body was not cut at CONTENT_LENGTH ($(status))"
printf 'path=/mnt/mmc/HugeLength' > /tmp/bhuge
OUT=$(env -i PATH="$DEVPATH" "${PAGE_ENV[@]}" SCRIPT_NAME=/create REQUEST_METHOD=POST CONTENT_TYPE='application/x-www-form-urlencoded' CONTENT_LENGTH=99999999999999999999 $SH "$CGI" < /tmp/bhuge 2>/dev/null)
[ -d /mnt/mmc/HugeLength ] && ok "a CONTENT_LENGTH too long for the shell to compare is capped at 64 KB, not an error" || bad "huge CONTENT_LENGTH ($(status))"

echo; echo "############ ONLY THE PAGE: another site's request, or one by a name, changes and reads nothing"
# A browser sends a request wherever a page points it: another site's link or form, or a site's own name
# pointed at the Q2 (DNS rebinding), which could also read the replies. thttpd passes Host (no port) and Referer.
card() { (cd /mnt/mmc && find . | sort && find . -type f -exec cat {} + | md5sum); }  # every name on the card, and its files' bytes
keep() { rm -rf /mnt/mmc/Keep; mkdir -p /mnt/mmc/Keep/Album; echo x > /mnt/mmc/Keep/Album/01.flac; CARD0=$(card); }  # before each case
kept() { [ "$(card)" = "$CARD0" ]; }  # a refused request left the whole card as it was
keep; run delete GET 'path=/mnt/mmc/Keep' '' -
{ [ "$(status)" = 403 ] && kept; } && ok "delete by GET (another site's <img>) refused" || bad "GET delete ($(status))"
for m in HEAD PUT DELETE; do  # thttpd hands a CGI these too, and a page elsewhere can have a HEAD sent
  keep; run delete "$m" 'path=/mnt/mmc/Keep' '' -
  { [ "$(status)" = 403 ] && kept; } && ok "delete by $m refused" || bad "$m delete ($(status))"
done
for TR in http://evil.example/page.html "" http://192.168.1.5:8888.evil.example/ http://evil.example/?http://192.168.1.5:8888/ http://192.168.1.5:8080/ http://192.168.1.50:8888/ ftp://192.168.1.5:8888/ 192.168.1.5:8888/; do
  keep; post delete /mnt/mmc/Keep
  { [ "$(status)" = 403 ] && kept; } && ok "delete with Referer '$TR' refused" || bad "delete with Referer '$TR' ($(status))"
done
TR=http://192.168.1.5:8888/; SAVED_TH=$TH
for TH in evil.example q2.local localhost 1.2.3 1.2.3.4.5 1.2.3.4.example 192.168.1.5x .1.2.3 1..2.3 1.2.3.; do
  keep; TR="http://$TH:8888/"; post delete /mnt/mmc/Keep; d=$(status)
  run list GET 'path=/mnt/mmc' '' -
  { [ "$d" = 403 ] && [ "$(status)" = 403 ] && ! leaks Keep && kept; } && ok "Host '$TH': list and delete refused, nothing in the reply" || bad "Host '$TH' (delete $d, list $(status))"
done
keep; TH=evil.example; run download GET 'path=/mnt/mmc/Keep/Album/01.flac' '' -
[ "$(status)" = 403 ] && ok "download by a name pointed at the Q2 refused" || bad "download by a name ($(status))"
TH=10.0.0.7; TR=http://10.0.0.7:8888/; run list GET 'path=/mnt/mmc' '' -
[ "$(status)" != 403 ] && leaks Keep && ok "another numeric address lists" || bad "numeric address list ($(status))"
TH=''; run list GET 'path=/mnt/mmc' '' -
{ [ "$(status)" != 403 ] && leaks Keep; } && ok "no Host (not a browser) lists" || bad "no-Host list ($(status))"
TR=http://:8888/; post create /mnt/mmc/NoHost
{ [ "$(status)" = 403 ] && kept; } && ok "no Host: create refused, whatever the Referer" || bad "no-Host create ($(status))"
TH='[fe80'; TR='http://[fe80::1]:8888/'; run list GET 'path=/mnt/mmc' '' -
{ [ "$(status)" != 403 ] && leaks Keep; } && ok "an IPv6 address (thttpd's cut of it) lists" || bad "IPv6 list ($(status))"
post create /mnt/mmc/Six
{ [ "$(status)" = 403 ] && kept; } && ok "an IPv6 address: create refused (its Host is cut, so its page can't be told)" || bad "IPv6 create ($(status))"
TH='[*'; TR='http://[evil]:8888/'; post create /mnt/mmc/Six
{ [ "$(status)" = 403 ] && kept; } && ok "a Host's characters are no pattern for the Referer to match" || bad "Host read as a pattern ($(status))"
TH=$SAVED_TH; TR=http://evil.example/
keep; mp /tmp/mp_xs ----q2xs /mnt/mmc/Keep up.txt hello
run upload POST '' 'multipart/form-data; boundary=----q2xs' /tmp/mp_xs
{ [ "$(status)" = 403 ] && kept; } && ok "upload with another site's Referer refused, nothing written" || bad "foreign upload ($(status))"
post cgi-bin/delete.cgi /mnt/mmc/Keep
{ [ "$(status)" = 403 ] && kept; } && ok "delete by the /cgi-bin/delete.cgi route with another site's Referer refused" || bad "foreign delete by /cgi-bin ($(status))"
post move /mnt/mmc/Keep
{ [ "$(status)" = 403 ] && kept; } && ok "an action other than list and download is held to the same rule" || bad "foreign unknown action ($(status))"
TR=http://192.168.1.5:8888/; keep; post move /mnt/mmc/Keep
{ [ "$(status)" = 404 ] && kept; } && ok "from the page, an action there isn't is not found" || bad "page unknown action ($(status))"
TR=http://192.168.1.5:8888/index.html
run upload POST '' 'multipart/form-data; boundary=----q2xs' /tmp/mp_xs
[ "$(cat /mnt/mmc/Keep/up.txt 2>/dev/null)" = hello ] && ok "the page's own upload (Referer the page's index.html) writes" || bad "page upload ($(status))"
post cgi-bin/delete.cgi /mnt/mmc/Keep/up.txt
{ [ "$(status)" != 403 ] && [ ! -e /mnt/mmc/Keep/up.txt ]; } && ok "the page's own delete by the /cgi-bin/delete.cgi route removes the file" || bad "page delete by /cgi-bin ($(status))"
post delete /mnt/mmc/Keep
{ [ "$(status)" != 403 ] && [ ! -e /mnt/mmc/Keep ]; } && ok "the page's own delete removes the folder" || bad "page delete ($(status))"
TR=http://192.168.1.5:8888/

echo; echo "############ MULTIPART NEWLINES: content is kept to the byte whatever newlines it holds"
# busybox awk takes RS="\0" as an empty RS (paragraph mode): a record's leading newlines are dropped,
# so a newline among the content's last two bytes moved the content's end and the file lost bytes.
NL="nl_last_but_one nl_two_at_end nl_one_at_end nl_at_start nl_only blank_lines_then_binary separator_byte"
python3 -c "
import os
cases = {'nl_last_but_one': b'line one\nX', 'nl_two_at_end': b'ends in a blank line\n\n', 'nl_one_at_end': b'ends in a newline\n',
         'nl_at_start': b'\n\nstarts with blank lines', 'nl_only': b'\n\n\n',
         'blank_lines_then_binary': b'a\n\nb\n\n\n' + os.urandom(70000) + b'\n\x00',
         'separator_byte': b'\x1e\nholds the byte the parser splits records at\x1e\x00\n\x1e'}
assert sorted(cases) == sorted('$NL'.split())
for name, content in cases.items():
    bnd = b'----q2nl'
    open('/tmp/expect.' + name, 'wb').write(content)
    open('/tmp/mp_' + name, 'wb').write(
        b'--' + bnd + b'\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n--' + bnd
        + b'\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"' + name.encode() + b'.bin\"\r\n'
        + b'Content-Type: application/octet-stream\r\n\r\n' + content + b'\r\n--' + bnd + b'--\r\n')"
for c in $NL; do
  run upload POST '' 'multipart/form-data; boundary=----q2nl' /tmp/mp_$c
  cmp -s /mnt/mmc/$c.bin /tmp/expect.$c && ok "upload byte-exact: $c" || bad "upload $c differs ($(stat -c %s /mnt/mmc/$c.bin 2>/dev/null) bytes stored, $(stat -c %s /tmp/expect.$c) sent; status $(status))"
done

echo; echo "############ BINARY INTEGRITY: an upload neither changes, drops nor adds a byte of the content"
# The header lines before the content are read with ash's read and the closing boundary is cut off the
# end, so the bytes that could move either end (NUL, \1, tab, LF, CR, \036, space, '-', DEL, 0x80,
# 0xff) are put alone, at the content's start, and as every pair at its end. Then random bytes.
MX=/tmp/mx; rm -rf "$MX"; mkdir -p "$MX"
python3 -c "
import random
special = [0x00, 0x01, 0x09, 0x0a, 0x0d, 0x1e, 0x20, 0x2d, 0x7f, 0x80, 0xff]
bnd = b'----q2mx'
cases = {'whole_closing_line_inside': b'before\r\n--' + bnd + b'--\r\nafter'}
for a in special:
    cases['one_%02x' % a] = bytes([a])
    cases['start_%02x' % a] = bytes([a, a]) + b'then ordinary text'
    for b in special:
        cases['end_%02x_%02x' % (a, b)] = b'ordinary text then' + bytes([a, b])
rnd = random.Random(20261112)
for i in range(40):
    cases['random_%02d' % i] = bytes(rnd.getrandbits(8) for _ in range(rnd.choice([1, 2, 3, 7, 64, 500, 3000])))
for name, content in cases.items():
    open('$MX/' + name + '.expect', 'wb').write(content)
    open('$MX/' + name + '.body', 'wb').write(
        b'--' + bnd + b'\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/mx\r\n--' + bnd
        + b'\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"' + name.encode() + b'\"\r\n'
        + b'Content-Type: application/octet-stream\r\n\r\n' + content + b'\r\n--' + bnd + b'--\r\n')"
mx() { # <group> <what it is>: every body of the group uploaded and compared with what was sent
  local n=0 wrong="" f c
  for f in "$MX/$1"*.body; do
    c=${f##*/}; c=${c%.body}; n=$((n+1))
    run upload POST '' 'multipart/form-data; boundary=----q2mx' "$f"
    cmp -s "/mnt/mmc/mx/$c" "$MX/$c.expect" || wrong="$wrong $c($(status))"
  done
  [ -z "$wrong" ] && ok "byte-exact: $2 ($n uploads)" || bad "not byte-exact: $2:$wrong"
}
mx one_ "a one-byte file of each special byte"
mx start_ "content starting with each special byte, twice"
mx end_ "content ending in every pair of special bytes"
mx whole_ "content holding a whole closing-boundary line"
mx random_ "random bytes, 1 to 3000 long"
# The ending must be exactly CRLF and the closing boundary, or the upload is refused. Here the closing boundary follows a bare LF, not CRLF: taking
# the two bytes before the boundary for a CRLF would store "AB" for "ABC".
printf -- "------q2lf\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n/mnt/mmc/\r\n------q2lf\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"lf.txt\"\r\n\r\nABC\n------q2lf--\r\n" > /tmp/mp_lf
run upload POST '' 'multipart/form-data; boundary=----q2lf' /tmp/mp_lf
{ [ "$(status)" = 400 ] && [ ! -e /mnt/mmc/lf.txt ]; } && ok "a closing boundary after a bare LF is refused, not stored a byte short" || bad "bare-LF closing boundary ($(status), stored '$(cat /mnt/mmc/lf.txt 2>/dev/null)')"

echo; echo "############ MULTIPART VALUES: a bare LF in a value cannot pass for the request's framing"
# Each field is a line of its own, so a bare LF in a value ends the line early and the next line is
# not the boundary. In #342's awk parser, which handed the shell a line per value, in the path field,
# "F -0" passed for the offset and the sender's whole envelope was stored as the file; an offset
# with a leading zero was checked as decimal and cut as octal; "F" and "N" lines stood in for a file
# part that was not there. In the file name, a "P" line named the folder. Only the sender's own
# bytes each time, but not the file that was sent.
python3 -c "
bnd = b'----q2fv'
hp = b'--' + bnd + b'\r\nContent-Disposition: form-data; name=\"path\"\r\n\r\n'
hf = lambda n: b'--' + bnd + b'\r\nContent-Disposition: form-data; name=\"files[]\"; filename=\"' + n + b'\"\r\nContent-Type: application/octet-stream\r\n\r\n'
end = b'--' + bnd + b'--\r\n'
open('/tmp/fv_offset_minus_zero', 'wb').write(hp + b'/mnt/mmc/fv\nF -0\r\n' + hf(b'a.txt') + b'CONTENT\r\n' + end + b'\r\n')
open('/tmp/fv_no_file_part', 'wb').write(hp + b'/mnt/mmc/fv\nF %d\nN b.txt' % len(hp) + b'\r\n' + end)
for k in range(400):                        # pad the path until the content's offset reads differently as octal
    off = 0
    for _ in range(8):
        pre = hp + b'/mnt/mmc/fv' + b'/' * k + b'\nF 0%d\r\n' % off + hf(b'c.txt')
        if len(pre) == off: break
        off = len(pre)
    if len(pre) == off and set(str(off)) <= set('01234567') and int(str(off), 8) != off: break
else: raise SystemExit('no offset that reads as octal')
open('/tmp/fv_offset_leading_zero', 'wb').write(pre + b'CONTENT\r\n' + end)
open('/tmp/fv_path_from_file_name', 'wb').write(hf(b'd.txt\nP /mnt/mmc/fv') + b'CONTENT\r\n' + end)"
for c in offset_minus_zero no_file_part offset_leading_zero path_from_file_name; do
  rm -rf /mnt/mmc/fv
  run upload POST '' 'multipart/form-data; boundary=----q2fv' /tmp/fv_$c
  { refused && [ ! -e /mnt/mmc/fv ]; } && ok "a line written through a value is refused, nothing stored: $c" || bad "a value wrote a parser line ($c): status $(status), stored: $(ls /mnt/mmc/fv 2>/dev/null | tr '\n' ' ')"
done

echo; echo "############ FAT 8.3 SHORT NAMES: a hidden entry is refused by its second name too"
# FAT32 keeps an 8.3 short name beside every long name and the kernel resolves either, so the dot
# rule alone let .scrobble.ini be read, replaced and deleted as SCROBB~1.INI. q2cgi's hidden()
# compares files, not names. Only a FAT mount has such names: run with --fat (see the header).
if [ "$FS" = vfat ]; then
  before=$pass
  rm -rf /mnt/mmc/.scrobble.ini /mnt/mmc/.spotify
  printf 'SECRETKEY' > /mnt/mmc/.scrobble.ini; printf 'LISTENS' > /mnt/mmc/.scrobbler.log
  mkdir -p /mnt/mmc/.spotify/cache /mnt/mmc/Albums/.private
  printf 'LAUNCHER' > /mnt/mmc/.spotify/run; printf 'LOGIN' > /mnt/mmc/.spotify/cache/credentials.json
  printf 'NOTES' > /mnt/mmc/Albums/.private/notes.txt; printf 'song' > "/mnt/mmc/Albums/A Long Song Name.flac"
  short() { # <long path> <base> <extension>: the short name the kernel resolves to that entry, by trying the numeric tails
    local i; for i in 1 2 3 4 5 6 7 8 9; do [ "${1%/*}/$2~$i$3" -ef "$1" ] && { echo "$2~$i$3"; return; }; done
  }
  A_INI=$(short /mnt/mmc/.scrobble.ini SCROBB .INI); A_LOG=$(short /mnt/mmc/.scrobbler.log SCROBB .LOG)
  A_SPOT=$(short /mnt/mmc/.spotify SPOTIF ''); A_PRIV=$(short /mnt/mmc/Albums/.private PRIVAT '')
  A_SONG=$(short "/mnt/mmc/Albums/A Long Song Name.flac" ALONGS .FLA)
  if [ -n "$A_INI" ] && [ -n "$A_LOG" ] && [ -n "$A_SPOT" ] && [ -n "$A_PRIV" ] && [ -n "$A_SONG" ]; then
    ok "the kernel resolves short names here ($A_INI, $A_LOG, $A_SPOT, $A_PRIV, $A_SONG)"
  else bad "no short name found for a long-named entry: the cases below prove nothing"; fi
  run download GET "path=/mnt/mmc/$A_INI" '' -
  { refused && ! leaks SECRETKEY; } && ok "download of .scrobble.ini by its short name refused, no leak" || bad "short-name download ($(status))"
  run download GET "path=/mnt/mmc/$(printf '%s' "$A_INI" | tr 'A-Z' 'a-z')" '' -
  { refused && ! leaks SECRETKEY; } && ok "the same in lower case refused" || bad "lower-case short-name download ($(status))"
  run download GET "path=/mnt/mmc/$A_INI." '' -              # FAT drops a name's trailing dots
  { refused && ! leaks SECRETKEY; } && ok "the same with a trailing dot refused" || bad "trailing-dot short-name download ($(status))"
  run list GET "path=/mnt/mmc/$A_SPOT" '' -
  { refused && ! leaks cache; } && ok "list of .spotify by its short name refused" || bad "short-name list ($(status))"
  run download GET "path=/mnt/mmc/$A_SPOT/cache/credentials.json" '' -
  { refused && ! leaks LOGIN; } && ok "download from inside .spotify by its short name refused, no leak" || bad "short-name folder download ($(status))"
  run download GET "path=/mnt/mmc/Albums/$A_PRIV/notes.txt" '' -
  { refused && ! leaks NOTES; } && ok "a hidden folder inside a folder refused by its short name" || bad "nested short-name download ($(status))"
  post create "/mnt/mmc/$A_SPOT/planted"
  { refused && [ ! -e /mnt/mmc/.spotify/planted ]; } && ok "create inside .spotify by its short name refused, nothing made" || bad "short-name create ($(status))"
  post delete "/mnt/mmc/$A_LOG"
  { refused && [ "$(cat /mnt/mmc/.scrobbler.log)" = LISTENS ]; } && ok "delete of .scrobbler.log by its short name refused" || bad "short-name delete ($(status))"
  post delete "/mnt/mmc/$A_SPOT"
  { refused && [ -f /mnt/mmc/.spotify/cache/credentials.json ]; } && ok "delete of .spotify by its short name refused" || bad "short-name folder delete ($(status))"
  mp /tmp/mp_a1 ----q2a1 "/mnt/mmc/$A_SPOT" run ATTACKER
  run upload POST '' 'multipart/form-data; boundary=----q2a1' /tmp/mp_a1
  { refused && [ "$(cat /mnt/mmc/.spotify/run)" = LAUNCHER ]; } && ok "upload into .spotify by its short name refused, its launcher untouched" || bad "short-name upload ($(status), run='$(cat /mnt/mmc/.spotify/run)')"
  mp /tmp/mp_a2 ----q2a2 /mnt/mmc/ "$A_INI" ATTACKER
  run upload POST '' 'multipart/form-data; boundary=----q2a2' /tmp/mp_a2
  { refused && [ "$(cat /mnt/mmc/.scrobble.ini)" = SECRETKEY ]; } && ok "upload of a file named as .scrobble.ini's short name refused, the file untouched" || bad "short-name file upload ($(status), now='$(cat /mnt/mmc/.scrobble.ini)')"
  # files are compared, not names: ordinary entries keep working by their short name and in another case
  run download GET "path=/mnt/mmc/Albums/$A_SONG" '' -
  [ "$(body)" = song ] && ok "an ordinary file still downloads by its own short name" || bad "ordinary short name ($(status))"
  run download GET 'path=/mnt/mmc/ALBUMS/a long song name.FLAC' '' -
  [ "$(body)" = song ] && ok "an ordinary file still downloads in another case" || bad "another case ($(status))"
  post create '/mnt/mmc/albums/New+Sub'
  [ -d "/mnt/mmc/Albums/New Sub" ] && ok "create under another case of a folder lands in that folder" || bad "create under another case ($(status))"
  mp /tmp/mp_a3 ----q2a3 /mnt/mmc/ALBUMS 'a long song name.flac' newer
  run upload POST '' 'multipart/form-data; boundary=----q2a3' /tmp/mp_a3
  [ "$(cat "/mnt/mmc/Albums/A Long Song Name.flac")" = newer ] && ok "upload over an ordinary file in another case replaces it" || bad "upload in another case ($(status))"
  # A hidden file made while an upload under its short name is under way (the firmware makes
  # .scrobbler.log.tmp afresh at each rewrite of the log): refused at the second check, not replaced and
  # not written into. Its short name is learnt from it first, then it is made again mid-upload,
  # and a case counts only if the kernel gave it that name again (/tmp/midway.same).
  printf 'LISTENS' > /mnt/mmc/.scrobbler.log.tmp; A_TMP=$(short /mnt/mmc/.scrobbler.log.tmp SCROBB .TMP)
  rm -f /mnt/mmc/.scrobbler.log.tmp
  if [ -n "$A_TMP" ]; then
    rm -f /tmp/midway.same; mp /tmp/mp_a4 ----q2a4 /mnt/mmc/ "$A_TMP" ATTACKER
    midway /tmp/mp_a4 ----q2a4 'printf LISTENS > /mnt/mmc/.scrobbler.log.tmp; [ "/mnt/mmc/$A_TMP" -ef /mnt/mmc/.scrobbler.log.tmp ] && : > /tmp/midway.same'
    { [ -e /tmp/midway.ran ] && [ -e /tmp/midway.same ] && refused && [ "$(cat /mnt/mmc/.scrobbler.log.tmp)" = LISTENS ] && ! ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1; } && ok "a hidden file made during an upload under its short name: refused, the file untouched" || bad "hidden file made during an upload ($(status), now='$(cat /mnt/mmc/.scrobbler.log.tmp 2>/dev/null)')"
  else
    bad "no short name found for .scrobbler.log.tmp, so the mid-upload case can't run"
  fi
  rm -rf /mnt/mmc/.scrobbler.log.tmp
  # Network Update's part by its short name (firmware()): a rename over that name would replace the part itself
  rm -f /mnt/mmc/update.tar.part; printf 'PART' > /mnt/mmc/update.tar.part; A_PART=$(short /mnt/mmc/update.tar.part UPDATE .PAR)
  if [ -n "$A_PART" ]; then
    mp /tmp/mp_a5 ----q2a5 /mnt/mmc/ "$A_PART" ATTACKER
    run upload POST '' 'multipart/form-data; boundary=----q2a5' /tmp/mp_a5
    { refused && [ "$(cat /mnt/mmc/update.tar.part)" = PART ]; } && ok "upload under update.tar.part's short name ($A_PART) refused, the part untouched" || bad "short-name upload over update.tar.part ($(status), now='$(cat /mnt/mmc/update.tar.part 2>/dev/null)')"
  else
    bad "no short name found for update.tar.part, so its case can't run"
  fi
  rm -f /mnt/mmc/update.tar.part
  echo "  FAT short-name cases passed: $((pass - before))"
else
  echo "  SKIP: /mnt/mmc is a $FS, which keeps no short names: run with --fat (see the header) for these 18 cases"
fi

echo; echo "############ FIRMWARE: the image the updater flashes never comes from this page"
# The card root's update.tar is what TF card update flashes, by MD5s the tar itself carries;
# update.tar.part is what Network Update checks and then renames over it.
fw_up() { mp /tmp/mp_fw ----q2fw "$1" "$2" ATTACKER; run upload POST '' 'multipart/form-data; boundary=----q2fw' /tmp/mp_fw; }
rm -rf /mnt/mmc/update.tar* /mnt/mmc/UPDATE.TAR* /mnt/mmc/Update.Tar*
keep
for f in update.tar UPDATE.TAR Update.Tar update.tar. 'update.tar ' 'update.tar. .' update.tar.part UPDATE.TAR.PART Update.tar.Part.; do
  fw_up /mnt/mmc/ "$f"
  { refused && kept; } && ok "upload of '$f' to the card's root refused, nothing made" || bad "upload of '$f' ($(status))"
  rm -f "/mnt/mmc/$f"
done
printf OWNER > /mnt/mmc/update.tar; printf PART > /mnt/mmc/update.tar.part
fw_up /mnt/mmc/ update.tar; { refused && [ "$(cat /mnt/mmc/update.tar)" = OWNER ]; } && ok "the owner's update.tar is not replaced" || bad "update.tar replaced ($(status), now '$(cat /mnt/mmc/update.tar)')"
fw_up /mnt/mmc/ update.tar.part; { refused && [ "$(cat /mnt/mmc/update.tar.part)" = PART ]; } && ok "Network Update's download is not replaced" || bad "update.tar.part replaced ($(status), now '$(cat /mnt/mmc/update.tar.part)')"
fw_up /mnt/mmc update.tar; { refused && [ "$(cat /mnt/mmc/update.tar)" = OWNER ]; } && ok "nor with the root named without its slash" || bad "update.tar by /mnt/mmc ($(status))"
# a card with symlinks (FAT has none): the root reached through one is still the root
if ln -s /mnt/mmc /mnt/mmc/Keep/root 2>/dev/null; then
  fw_up /mnt/mmc/Keep/root update.tar; { refused && [ "$(cat /mnt/mmc/update.tar)" = OWNER ]; } && ok "update.tar through a symlink to the root refused" || bad "update.tar through a symlink ($(status), now '$(cat /mnt/mmc/update.tar)')"
  rm -f /mnt/mmc/Keep/root
elif [ "$FS" = vfat ]; then
  echo "  SKIP: FAT has no symlinks to the card root"
else
  bad "cannot create the symlink to the root on tmpfs"
fi
# The card's other name for the part is refused as well. On FAT that is its short name (the FAT section's
# case); here a link beside it stands in, which firmware() refuses the same way.
if ln /mnt/mmc/update.tar.part /mnt/mmc/Second.bin 2>/dev/null; then
  fw_up /mnt/mmc/ Second.bin; { refused && [ "$(cat /mnt/mmc/Second.bin)" = PART ]; } && ok "upload under a second name for update.tar.part refused" || bad "second name for update.tar.part ($(status), now '$(cat /mnt/mmc/Second.bin)')"
  rm -f /mnt/mmc/Second.bin /mnt/mmc/update.tar.part   # and the part made, under that name too, while an upload is under way
  mp /tmp/mp_fw2 ----q2fw2 /mnt/mmc/ Second.bin ATTACKER
  midway /tmp/mp_fw2 ----q2fw2 'printf PART > /mnt/mmc/update.tar.part; ln /mnt/mmc/update.tar.part /mnt/mmc/Second.bin'
  { [ -e /tmp/midway.ran ] && refused && [ "$(cat /mnt/mmc/Second.bin)" = PART ] && ! ls /mnt/mmc/.q2upload/out.* > /dev/null 2>&1; } && ok "the part made under an upload's name during it: refused, no work file left" || bad "the part made during an upload ($(status), now '$(cat /mnt/mmc/Second.bin 2>/dev/null)')"
  rm -f /mnt/mmc/Second.bin
else
  echo "  SKIP: this filesystem has no hard links: these 2 cases need one"
fi
# seeing it, fetching it and deleting it are any file's
run list GET 'path=/mnt/mmc/' '' -; leaks 'update\.tar' && ok "update.tar is listed" || bad "update.tar not listed ($(status))"
run download GET 'path=/mnt/mmc/update.tar' '' -; [ "$(body)" = OWNER ] && ok "update.tar downloads" || bad "update.tar download ($(status))"
post delete /mnt/mmc/update.tar; [ ! -e /mnt/mmc/update.tar ] && ok "update.tar can be deleted" || bad "update.tar delete ($(status))"
rm -f /mnt/mmc/update.tar.part
# the two names are the root's alone, and no other name is theirs
for f in update.tar update.tar.part; do
  fw_up /mnt/mmc/Keep "$f"; [ "$(cat "/mnt/mmc/Keep/$f" 2>/dev/null)" = ATTACKER ] && ok "'$f' in a folder is an ordinary file" || bad "'$f' in a folder ($(status))"
done
for f in update.tar.gz update.tarx 'my update.tar' update.zip firmware.bin update.tar.part2; do
  fw_up /mnt/mmc/ "$f"; [ "$(cat "/mnt/mmc/$f" 2>/dev/null)" = ATTACKER ] && ok "'$f' in the root is an ordinary file" || bad "'$f' in the root ($(status))"
  rm -f "/mnt/mmc/$f"
done
rm -rf /mnt/mmc/Keep

echo; echo "############ REMOTE KEY: q2remote's key neither leaves nor arrives by this page"
# On a --dev build whoever knows the card root's q2remote.key has a root shell (docs/remote.md), and
# it is read again at each connection. q2remote push writes a new one to q2remote.key.part first.
rm -f /mnt/mmc/q2remote.key; keep
for f in q2remote.key Q2REMOTE.KEY Q2Remote.Key. 'q2remote.key ' q2remote.key.part; do
  fw_up /mnt/mmc/ "$f"
  { refused && kept; } && ok "upload of '$f' to the card's root refused, nothing made" || bad "upload of '$f' ($(status))"
  rm -f "/mnt/mmc/$f"
done
for k in q2remote.key.part q2remote.key; do
  printf SECRETKEY > "/mnt/mmc/$k"
  fw_up /mnt/mmc/ "$k"; { refused && [ "$(cat "/mnt/mmc/$k")" = SECRETKEY ]; } && ok "the owner's $k is not replaced" || bad "$k replaced ($(status))"
  run download GET "path=/mnt/mmc/$k" '' -; { refused && ! leaks SECRETKEY; } && ok "download of $k refused" || bad "$k download ($(status))"
  run download GET "path=/mnt/mmc/Keep/../$k" '' -; ! leaks SECRETKEY && ok "nor by a path back up to it" || bad "$k by a path ($(status))"
  if [ "$FS" = vfat ]; then
    run download GET "path=/mnt/mmc/${k^^}" '' -; { refused && ! leaks SECRETKEY; } && ok "nor in another case" || bad "$k in another case ($(status))"
  fi
  if ln "/mnt/mmc/$k" /mnt/mmc/Second.bin 2>/dev/null; then
    run download GET 'path=/mnt/mmc/Second.bin' '' -; { refused && ! leaks SECRETKEY; } && ok "nor by a second name for it" || bad "$k by a second name ($(status))"
    fw_up /mnt/mmc/ Second.bin; { refused && [ "$(cat "/mnt/mmc/$k")" = SECRETKEY ]; } && ok "nor replaced by one" || bad "upload to a second name for $k ($(status))"
    rm -f /mnt/mmc/Second.bin
  fi
done
rm -f /mnt/mmc/q2remote.key.part
post delete /mnt/mmc/q2remote.key; [ ! -e /mnt/mmc/q2remote.key ] && ok "q2remote.key can be deleted, which ends q2remote's access" || bad "q2remote.key delete ($(status))"
# the name is the root's alone, and no other name is its
fw_up /mnt/mmc/Keep q2remote.key; run download GET 'path=/mnt/mmc/Keep/q2remote.key' '' -
[ "$(body)" = ATTACKER ] && ok "'q2remote.key' in a folder is an ordinary file" || bad "'q2remote.key' in a folder ($(status))"
fw_up /mnt/mmc/ q2remote.key.txt; run download GET 'path=/mnt/mmc/q2remote.key.txt' '' -
[ "$(body)" = ATTACKER ] && ok "'q2remote.key.txt' in the root is an ordinary file" || bad "'q2remote.key.txt' in the root ($(status))"
rm -rf /mnt/mmc/Keep /mnt/mmc/q2remote.key.txt

echo; echo "############ DEVICE APPLET: no dependency on 'stat' (absent from the device's busybox, which has stock 1.31.1's applets)"
grep -qE 'stat -c|busybox stat' "$CGI" && bad "q2cgi invokes the 'stat' applet, which the device busybox lacks" || ok "no 'stat' applet dependency (size via ls -ln, mtime via date -r)"

echo; echo "############ FILESYSTEM BOUNDARY"
ls /tmp/pwned* 2>/dev/null && bad "markers leaked" || ok "no injection markers anywhere"

echo; echo "============ RESULT: $pass passed, $fail failed"; [ "$fail" = 0 ]
