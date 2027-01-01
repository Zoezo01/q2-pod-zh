#!/usr/bin/env python3
"""Boot logo size and --dev tag checks; optionally pass the stock ZIP to test packaging with a custom logo and quoted paths too."""
import io, math, re, sys; sys.path.insert(0, sys.path[0] + '/../tools')  # tools/ first: test/build.py must import tools/build.py
from build import jal, j, ICONS, LABELS, relabel, ROOT, STOCK_EQ, STOCK_PAGES, TAG, dev_tag, jpeg_size, FONT, TAG_C, patch_m4b_cover, TAGLIB, patch_id3_frames, WEB, patch_web, DEFAULT_CONFIG, default_config, DAC_HOOK

logo = (ROOT/'assets/boot-logo.jpg').read_bytes()
assert jpeg_size(logo) == (320, 375)

# --dev tags: five characters, one per build number, never a release's.
tags = [dev_tag(n) for n in range(1, 36**3)]
assert tags[:2] == ['V001i', 'V002i'] and tags[35] == 'V010i' and tags[-1] == 'VZZZi'
assert len(set(tags)) == len(tags) and all(len(t) == 5 for t in tags) and TAG not in tags
assert dev_tag(36**3) == 'V001i'
assert re.fullmatch(r'V\d{4}', TAG), TAG  # a release's V1800, its beta 2's V1802
print('Dev build tag checks passed.')

def boot_check():
    """S90play's dual boot (build.py BOOT_HOOK) under the host sh, with stand-in programs."""
    import os, subprocess, tempfile, pathlib, shutil, time
    from build import BOOT_HOOK, WHEEL_LOG_HOOK, LOG_HOOK, TAKEOVER_FLAG, WIFI_OFF, BOOT_PICK, BOOT_CLIP_MS, STARTUP
    with tempfile.TemporaryDirectory(prefix='q2-boot-') as tmp:
        r = pathlib.Path(tmp)
        def host(hook, *beside):  # beside: the texts whose & stays, run in the background as on the Q2
            script = hook.decode()
            for text in beside: script = script.replace(text + ' &\n', text + ' @\n')
            script = script.replace(' &\n', '\n').replace(' @\n', ' &\n')
            for old in ('/mnt/', '/tmp/mmc_add', TAKEOVER_FLAG, '/usr/bin/q2boot', '/'+STARTUP, '/usr/bin/q2mpris', '/tmp/q2-bt', '/release/bin/demo', '/proc/mounts', '/tmp/q2-demo.log',
                        '/tmp/q2-scan-file', '/tmp/q2-scan.log', '/tmp/q2-art-file', '/tmp/q2-art.log', '/tmp/rtk_init_success', '/tmp/bt_startup'):
                script = script.replace(old, f'{r}{old}')
            script = script.replace('usleep 200000\n', ':\n').replace('usleep 500000', ':')
            # Use the same watchdog as S90play, shortened for this test.
            assert 5000 < BOOT_CLIP_MS <= 7000
            timeout = f'usleep {BOOT_CLIP_MS * 1000}; kill -9 $p'
            assert script.count(timeout) == 1
            script = script.replace(timeout, 'usleep 800000; kill -9 $p')
            assert script.count('echo 1 > /proc/sys/kernel/print-fatal-signals\n') == 1  # the PC's is left alone
            script = script.replace('/proc/sys/kernel/print-fatal-signals', f'{r}/fatal-signals')
            assert script.count('/proc/sys/') == 2 and script.count('/proc/sys/vm/') == script.count('/proc/sys/fs/') == 1
            script = script.replace('/proc/sys/vm/', f'{r}/vm-').replace('/proc/sys/fs/', f'{r}/fs-')
            # demo's stderr file, and its cap's minute: one pass here while {r}/minute exists
            script = script.replace('/tmp/q2-demo.err', f'{r}/tmp/q2-demo.err')
            # a --dev log's own tmpfs (build.py LOG_HOOK): capfs stands in for mount, failing unless {r}/capfs-ok exists
            script = script.replace('/tmp/q2-log', f'{r}/tmp/q2-log').replace('mount -t tmpfs', 'capfs')
            assert 'mount -t' not in script
            assert script.count('while sleep 60; do') == 1
            script = script.replace('while sleep 60; do', f'while [ -f {r}/minute ] && rm -f {r}/minute; do')
        # This script runs under the PC's own sh: the real killall -9 and ifconfig would take down the PC's network,
        # not a Q2's. So they never run here: a log line stands in, and the text must be gone before anything starts.
            assert script.count(WIFI_OFF) == 2  # before Rockbox, and the hand-over's late pass
            script = script.replace(WIFI_OFF, f'echo wifi >> {r}/order')
            script = script.replace('killall -9 bluetoothd bluealsa rtk_hciattach', 'kill_bluetooth')
            script = script.replace('/usr/bin/cmd_gpio set_func PD20 output0', 'reset_bluetooth')
            assert script.count('/usr/bin/cmd_gpio set_func PE22 output0') == 1  # Rockbox starts with charging allowed (S12 inhibits it)
            script = script.replace('/usr/bin/cmd_gpio', 'echo gpio >> ' + str(r) + '/order; : ')
            assert 'usleep 300000' in script  # Home's hand-over pauses before Rockbox: logged, its place is the point
            script = script.replace('usleep 300000', f'echo settle >> {r}/order')
            assert 'usleep 2000000' in script and ' ;; esac\n            kill $! 2>/dev/null\n' in script  # called off once the app is gone
            script = script.replace('usleep 2000000', f'echo late >> {r}/order')  # runs in line here: & is stripped above
            for real in ('killall -9', 'ifconfig', 'wlan0', 'wpa_supplicant', 'udhcpc', 'wifi_connect'): assert real not in script, real
            return script
        script = host(BOOT_HOOK[1].replace(b'usleep 200000\n', b'card\n'))  # Boot to's wait for the card: bin/card for each 0.2 s
        for d in ('proc', 'mnt/data', 'mnt/mmc/.rockbox', 'tmp', 'usr/bin', 'release/bin', 'bin'): (r/d).mkdir(parents=True)
        def exe(path, body): (r/path).write_text('#!/bin/sh\n' + body + '\n'); (r/path).chmod(0o755)
        exe('bin/card', ':')
        exe('bin/sync', f'echo >> {r}/syncs')  # not the PC's
        exe('bin/usleep', 'sleep $(printf %d.%06d $(($1/1000000)) $(($1%1000000)))')  # the bound's only one left: microseconds as seconds
        # Real host processes/GPIO must never be touched. A failed stand-in also checks that cleanup
        # cannot prevent demo from starting; reset observes whether both stale readiness files are gone.
        ready = (r/'tmp/rtk_init_success', r/'tmp/bt_startup')
        config = r/'mnt/data/config.ini'
        config.write_text('BT=1\nBTAUTOLINK=1\nBTLINKMAC=12:34:56:78:9A:BC\n')
        saved_config = config.read_bytes()
        exe('bin/kill_bluetooth', f'echo bt-stop >> {r}/order; [ ! -f {r}/bt-fail ]')
        exe('bin/reset_bluetooth', f'[ ! -e {ready[0]} ] && [ ! -e {ready[1]} ] || exit 2; echo bt-reset >> {r}/order; [ ! -f {r}/bt-fail ]')
        # demo takes a takeover app's row (leaves the flag, holding the takeover file's id) as many times as the
        # shortcuts file says
        flag, shortcuts, takeover = f'{r}{TAKEOVER_FLAG}', r/'shortcuts', r/'takeover'
        takeover.write_text('rockbox')
        # a demo that leaves q2-state (r/keep): it ended without ringnav_clean_end
        # and that finds links in /tmp guarded before it can start an app
        demo = (f'[ "$(cat {r}/fs-protected_symlinks)$(cat {r}/fs-protected_hardlinks)" = 11 ] || echo unguarded >> {r}/ran; '
                f'echo demo >> {r}/ran; echo demo >> {r}/order; n=$(cat {shortcuts}); '
                f'[ -f {r}/keep ] && echo running > {r}/mnt/data/q2-state; '
                f'[ "$n" -gt 0 ] && echo $((n - 1)) > {shortcuts} && cat {takeover} > {flag}; '
                f's=$(head -n1 {r}/code); [ $(wc -l < {r}/code) -gt 1 ] && sed -i 1d {r}/code; exit $s')  # one status per run, the last repeats
        exe('release/bin/demo', demo)
        mpris, record = r/'mpris', r/'tmp/q2-bt/nowplaying'  # q2mpris beside each demo (build.py MPRIS)
        exe('usr/bin/q2mpris', f'echo mpris >> {mpris}; echo old > {record}')
        # Rockbox's card app: its launcher, which power-on's Boot to and a takeover run, and its q2app
        launcher, manifest, target = r/'mnt/mmc/.rockbox/q2-rockbox', r/'mnt/mmc/.rockbox/q2app', r/'mnt/data/boot-target'
        def boot(held, card, code=81, shortcut=0, status=137, q2boot=None):
            shortcuts.write_text(f'{shortcut}\n')
            (r/'code').write_text(''.join(f'{c}\n' for c in (status if isinstance(status, (list, tuple)) else [status])))
            exe('usr/bin/q2boot', q2boot or 'exit ' + ('0' if held else '1'))
            if card: exe(launcher, f'pwd >> {r}/ran; echo rockbox >> {r}/order; exit {code}'); manifest.write_text('name=Rockbox\ntakeover=1\n')
            else: launcher.unlink(missing_ok=True); manifest.unlink(missing_ok=True)
            (r/'ran').write_text(''); (r/'order').write_text('')
            for marker in ready: marker.write_text('left by the preceding Bluetooth helpers\n')
            for setting in r.glob('fs-*'): setting.unlink()
            subprocess.run(['sh', '-c', script], check=True, env=dict(os.environ, PATH=f'{r}/bin:' + os.environ['PATH']))
            assert (config.read_bytes() if config.exists() else None) == saved_config
            ran = (r/'ran').read_text().split()
            assert all(not marker.exists() if any(p.startswith(f'{r}/mnt/mmc/.') for p in ran) else marker.exists() for marker in ready)
            return ran, target.exists() and target.read_text().strip()
        (r/'proc/mounts').write_text('')
        rockbox = [str(launcher.parent), 'demo']
        assert boot(False, True, 1) == (['demo'], False)        # Rockbox on the card, no Boot to: Q2 Pod
        target.write_text('rockbox')
        assert boot(False, False) == (['demo'], 'rockbox')      # Boot to: Rockbox, none on the card: Q2 Pod
        assert boot(False, True, 1) == (rockbox, 'rockbox')     # Boot to: Rockbox; a crash starts Q2 Pod
        assert (r/'mnt/mmc/.rockbox/q2-rockbox.log').read_text() == 'exit 1\n'  # as a takeover's
        assert boot(False, True) == (rockbox, 'rockbox')        # Boot stock OS (0x51): Q2 Pod starts, nothing saved
        assert boot(True, True, 1) == (['demo'], 'rockbox')     # Play/Pause held: Q2 Pod, this session
        assert boot(False, True, 1) == (rockbox, 'rockbox')     # the next power-on is Rockbox again
        for value in ('q2pod', 'rockbox', 'bad', '', 'q2pod\n', 'rockbox\n', 'rockbox-extra', 'stock\n'):
            target.write_text(value)
            expected = rockbox if value.rstrip('\n') == 'rockbox' else ['demo']
            assert boot(False, True, 0) == (expected, value.strip())
            assert boot(False, True, 1) == (expected, value.strip())  # restart preserves choice
            assert boot(True, True) == (['demo'], value.strip())
            assert boot(False, False) == (['demo'], value.strip())
            assert boot(True, True, 81, 1) == (['demo', *rockbox], value.strip())
        # Boot to's app is any takeover app's id, its q2app's takeover=1 as addon.c's number() reads it
        beat = r/'mnt/mmc/.beat'
        beat.mkdir(); exe('mnt/mmc/.beat/q2-beat', f'pwd >> {r}/ran; exit 0')
        target.write_text('beat\n')
        for q2app, runs in (('name=Beat\ntakeover=1\n', True), ('takeover=01', True), ('name=Beat\r\ntakeover=1\r\n', True), ('takeover=1x\n', True),
                            (None, False), ('takeover=0\n', False), ('takeover=10\n', False), ('takeover= 1\n', False), ('notakeover=1\n', False), ('name=takeover=1\n', False)):
            if q2app is None: (beat/'q2app').unlink(missing_ok=True)
            else: (beat/'q2app').write_text(q2app)
            assert boot(False, False) == ([str(beat), 'demo'] if runs else ['demo'], 'beat'), q2app
        assert (beat/'q2-beat.log').read_text() == 'exit 0\n'
        for bad in ('x/../beat', 'Beat', 'a b', '.beat', 'beat;x'):  # an id valid_id would refuse runs nothing
            target.write_text(bad); assert boot(False, False) == (['demo'], bad.strip())
        # A Boot to app can move before the player starts. Its working directory and environment
        # agree on both paths, even with an older installation alongside it.
        target.write_text('beat')
        (beat/'q2app').write_text('takeover=1\nrelocatable=1\r\n')
        exe(beat/'q2-beat', f'[ "$PWD" = "$Q2_APP_DIR" ] && pwd >> {r}/ran; exit 0')
        assert boot(False, False) == ([str(beat), 'demo'], 'beat')
        (r/'proc/mounts').write_text(f'/dev/mmcblk0p1 {r}/mnt/mmc vfat rw 0 0\n')
        nested = r/'mnt/mmc/.q2/apps/beat'
        exe(beat/'q2-beat', f'[ "$PWD" = "$Q2_APP_DIR" ] && wc -l < {r}/syncs >> {r}/started && pwd >> {r}/ran; exit 0')
        for _ in range(2):  # the folder's new name is on the card before the app runs, once
            (r/'syncs').write_text('')
            assert boot(False, False) == ([str(nested), 'demo'], 'beat') and not beat.exists()
        moved, there = map(int, (r/'started').read_text().split())
        assert moved == there + 1, (moved, there)
        takeover.write_text('beat')  # its row runs it there too, whatever Boot to says
        assert boot(True, False, shortcut=1) == (['demo', str(nested), 'demo'], 'beat') and (nested/'q2-beat.log').read_text() == 'exit 0\n'
        takeover.write_text('rockbox')
        beat.mkdir()
        exe(beat/'q2-beat', f'pwd >> {r}/ran')
        (beat/'q2app').write_text('takeover=1\n')
        assert boot(False, False) == ([str(nested), 'demo'], 'beat')
        (nested/'q2app').write_text('takeover=1\nrelocatable=0\n')
        assert boot(False, False) == ([str(beat), 'demo'], 'beat')
        (r/'proc/mounts').write_text('')
        shutil.rmtree(beat)
        target.unlink()
        # The card's marker with nothing mounted yet (stock's script makes it at the whole disk's event): Boot to's app
        # is waited for until the mount, 15 times at most, and a mounted card isn't
        card, slot, waits, mounted = launcher.parent, r/'slot', r/'waits', f'/dev/mmcblk0p1 {r}/mnt/mmc vfat rw 0 0\n'
        (r/'tmp/mmc_add').write_text(''); target.write_text('rockbox')
        for mount_at, runs, waited in ((3, True, 3), (15, True, 15), (16, False, 15)):
            exe(launcher, f'pwd >> {r}/ran; exit 0'); manifest.write_text('takeover=1\n'); launcher.rename(launcher.with_name('later'))
            waits.write_text(''); (r/'proc/mounts').write_text('')
            exe('bin/card', f'echo >> {waits}; [ $(wc -l < {waits}) -eq {mount_at} ] || exit 0; mv {card}/later {launcher}; '
                            f'echo "{mounted.strip()}" > {r}/proc/mounts')
            (r/'ran').write_text(''); shortcuts.write_text('0\n'); (r/'code').write_text('0\n')
            subprocess.run(['sh', '-c', script], check=True, env=dict(os.environ, PATH=f'{r}/bin:' + os.environ['PATH']))
            assert (r/'ran').read_text().split() == (rockbox if runs else ['demo']), mount_at
            assert len(waits.read_text()) == waited, mount_at
            (card/'later').unlink(missing_ok=True)
        waits.write_text(''); (r/'proc/mounts').write_text(mounted)
        assert boot(False, True, 1) == (rockbox, 'rockbox') and not waits.read_text()
        # A card gone read-only: its log can't be opened (a folder in its place stands in), and the app runs without it
        app_log = launcher.with_name('q2-rockbox.log')
        app_log.unlink(); app_log.mkdir()
        assert boot(False, True, 1) == (rockbox, 'rockbox')
        target.unlink()
        assert boot(True, True, 81, 1) == (['demo', *rockbox], False) and not any(app_log.iterdir())
        app_log.rmdir(); exe('bin/card', ':'); (r/'tmp/mmc_add').unlink(); (r/'proc/mounts').write_text('')
        # a takeover app's row: the app, then Q2 Pod again, as often as it is taken; the flag is gone after
        assert boot(True, True, 81, 1) == (['demo', *rockbox], False)
        assert (r/'mnt/mmc/.rockbox/q2-rockbox.log').read_text() == 'exit 81\n'  # the launcher's log, beside it
        mpris.write_text('')
        assert boot(False, True, 81, 2) == (['demo', *rockbox * 2], False) and not pathlib.Path(flag).exists()
        assert mpris.read_text().split() == ['mpris'] * 3 and not record.exists()  # one a demo run, its record gone after
        assert boot(True, False, 81, 1) == (['demo', 'demo'], False)  # not on the card: Q2 Pod again
        for bad in ('', 'x/../rockbox', 'Rockbox', 'a b'):  # an id valid_id would refuse runs nothing: Q2 Pod again
            takeover.write_text(bad)
            assert boot(True, True, 81, 1) == (['demo', 'demo'], False) and not pathlib.Path(flag).exists()
        takeover.write_text('rockbox')
        # Wi-Fi goes off before every start of Rockbox and at no other time; demo follows Rockbox whatever its status
        def order(*args, **kw): boot(*args, **kw); return (r/'order').read_text().split()
        session = ['gpio', 'wifi', 'rockbox', 'bt-stop', 'bt-reset', 'demo']  # Bluetooth goes off only after Rockbox
        target.write_text('rockbox')
        for code in (0, 1, 81, 137, 255): assert order(False, True, code) == session
        handover = ['settle', 'late', 'wifi']
        assert order(False, True, 81, 2) == session + [*handover, *session] * 2  # power-on doesn't wait, the row twice does
        target.unlink()
        assert order(True, True, 81, 1) == ['demo', *handover, *session]  # a takeover waits for what demo launched
        assert order(False, False) == ['demo']                  # no Rockbox on the card
        assert order(True, False, 81, 1) == ['demo', *handover, 'demo']  # nor when the row is taken
        assert order(True, True) == ['demo']                    # Play/Pause held
        target.write_text('q2pod'); assert order(False, True) == ['demo']; target.unlink()
        assert all(marker.exists() for marker in ready)  # no actual Rockbox execution: leave Bluetooth alone
        # q2mpris runs beside demo. It is told to end once demo has, and waited for: its player is withdrawn before an app starts
        q2mpris = '/usr/bin/q2mpris 2>>/tmp/q2-demo.err'
        was, script = script, host(BOOT_HOOK[1], q2mpris)
        exe('usr/bin/q2mpris', f'trap "sleep .2; echo mpris-end >> {r}/order; exit" TERM; : > {r}/up; for i in $(seq 200); do sleep .05; done')
        exe('release/bin/demo', f'for i in $(seq 100); do [ -f {r}/up ] && break; sleep .05; done; rm -f {r}/up; {demo}')
        assert order(True, True, 81, 1) == ['demo', 'mpris-end', *handover, *session, 'mpris-end']
        script = was
        exe('usr/bin/q2mpris', f'echo mpris >> {mpris}; echo old > {record}'); exe('release/bin/demo', demo)
        # Only the marked slot's MP4 starts q2startup. A still needs no player.
        mark, pid = pathlib.Path(f'{r}{BOOT_PICK}'), r/'player.pid'
        clip = pathlib.Path(f'{mark}-b.mp4')
        exe(STARTUP, f'echo "$1" >> {r}/order; grep -q hang "$1" && echo $$ > {pid} && exec sleep 30; exit 0')
        clip.write_bytes(b'clip')
        (r/'mnt/data/boot-gif').write_text('b\nold.gif')
        assert order(False, True) == ['demo']
        for bad in ('a\nstill.jpg', 'c\nbad.mp4', '../b\n', ''):
            mark.write_text(bad)
            assert order(False, True) == ['demo']
        mark.write_text('b\nwave.mp4')
        assert order(False, False) == [str(clip), 'demo']
        target.write_text('rockbox')
        assert order(False, True, 1) == [str(clip), *session]
        assert order(False, True, 1, q2boot=f'[ -e {r}/released ] && exit 1; touch {r}/released; exit 0') == [str(clip), 'demo']
        (r/'released').unlink()
        for line, plays in (('REDUCEMOTION=1', False), ('REDUCEMOTION=0', True), ('#REDUCEMOTION=1', True), ('REDUCEMOTION=10', True)):
            was = saved_config
            saved_config = was + f'{line}\nNPANIM=1\n'.encode()
            config.write_bytes(saved_config)
            assert order(False, True, 1) == [*([str(clip)] if plays else []), *session], line
            assert order(True, True) == [*([str(clip)] if plays else []), 'demo'], line
            config.write_bytes(was)
            saved_config = was
        clip.write_bytes(b'hang')
        started = time.monotonic()
        assert order(False, True, 1) == [str(clip), *session]
        assert 0.75 <= time.monotonic() - started < 2.5
        assert subprocess.run(['kill', '-0', pid.read_text().strip()], capture_output=True).returncode
        exe(STARTUP, 'exit 1')
        assert order(False, True, 1) == session
        mark.unlink()
        target.unlink()
        (r/'bt-fail').touch()
        for held, shortcut_count in ((False, 0), (True, 1)):
            target.write_text('rockbox')  # power-on's Rockbox, or a takeover's
            assert order(held, True, 137, shortcut_count) == (['demo', *handover, *session] if held else session)
            assert all(not marker.exists() for marker in ready)
            assert (r/'mnt/mmc/.rockbox/q2-rockbox.log').read_text() == 'exit 137\n'
        target.unlink()
        (r/'bt-fail').unlink()
        # an abnormal end of demo leaves its status on /mnt/data, which the next boot copies to a mounted card;
        # 0, 143 and a takeover's hand-over leave nothing
        crash, copy, mounts = r/'mnt/data/q2-crash.log', r/'mnt/mmc/q2-crash.log', r/'proc/mounts'
        def logged(status, card, shortcut=0):
            for f in (crash, copy): f.unlink(missing_ok=True)
            mounts.write_text(f'tmpfs /tmp tmpfs rw 0 0\n/dev/mmcblk0p1 {r}/mnt/mmc vfat rw 0 0\n' if card else '')
            boot(True, False, shortcut=shortcut, status=status)
            return crash.exists() and crash.read_text(), copy.exists() and copy.read_text()
        out, cp = logged(137, True)
        assert 'demo exit 137' in out and '== dmesg' in out and '== meminfo' in out and '== ps' in out and cp is False  # no card write while dying
        assert not crash.with_name('q2-crash.log.tmp').exists()  # written whole, then renamed
        mounts.write_text(''); boot(True, False, status=0); assert not copy.exists() and crash.exists()  # no card: kept for a later boot
        mounts.write_text(f'/dev/mmcblk0p1 {r}/mnt/mmc vfat rw 0 0\n'); boot(True, False, status=0)
        assert copy.read_text() == out and not crash.exists()  # the next boot with a card moves it there
        copy.write_text('kept'); boot(True, False, status=0); assert copy.read_text() == 'kept'  # and never brings it back
        # a crash before anyone reads the card keeps the one there as q2-crash.log.1, and that one as .2
        logs = copy, copy.with_name('q2-crash.log.1'), copy.with_name('q2-crash.log.2')
        def card(): return [f.exists() and f.read_text() for f in logs]
        def crashed(status): boot(True, False, status=status); return crash.read_text()
        for f in (crash, *logs): f.unlink(missing_ok=True)
        first, second = crashed(134), crashed(137)  # the second boot moves the first to the card
        boot(True, False, status=0)  # and this one the second
        assert card() == [second, first, False] and not crash.exists()
        third, fourth = crashed(138), crashed(139)
        boot(True, False, status=0)
        assert card() == [fourth, third, second]  # two kept before the newest, the oldest dropped
        boot(True, False, status=0); assert card() == [fourth, third, second]  # nothing new: nothing moves
        # a full card: the copy fails, so nothing moves and the log stays on /mnt/data for the next boot
        # and the part that did fit goes, not to hold the card's last space
        fifth = crashed(140); exe('bin/cp', 'for f; do :; done; printf part > "$f"; exit 1')
        boot(True, False, status=0); assert card() == [fourth, third, second] and crash.read_text() == fifth
        assert not copy.with_name('q2-crash.log.new').exists()
        (r/'bin/cp').unlink()
        boot(True, False, status=0); assert card() == [fifth, fourth, third] and not crash.exists()
        for f in logs: f.unlink()
        # demo starts at once, the log waiting for the card beside it: the card comes only once demo has run
        was, script = script, host(BOOT_HOOK[1].replace(b'usleep 500000', b'later'), q2mpris, 'rm -f $c\n        )')
        exe('bin/later', f'sleep .05; [ ! -s {r}/ran ] || echo "/dev/mmcblk0p1 {r}/mnt/mmc vfat rw 0 0" > {mounts}')
        crash.write_text(fifth); mounts.write_text(''); boot(True, False, status=0)
        for _ in range(100):
            if copy.exists() and not crash.exists(): break
            time.sleep(.05)
        assert card() == [fifth, False, False] and not crash.exists()
        script = was; copy.unlink()
        out, cp = logged(139, False)
        assert 'demo exit 139' in out and cp is False
        assert logged(0, True) == (False, False) and logged(143, True) == (False, False)
        assert logged([137, 0], True, 1) == (False, False)  # a takeover's kill, then a clean demo
        # 0 or 143 with q2-state still there was no clean end (ringnav_clean_end removes it first): logged as a crash
        keep, state = r/'keep', r/'mnt/data/q2-state'
        keep.write_text('')
        for status in (0, 143):
            out, cp = logged(status, False)
            assert f'== demo exit {status}\n' in out and '== dmesg' in out and cp is False and state.exists()
        keep.unlink(); state.unlink()
        # a library scan's and Coverflow's art build's records (tags.c crash_note): the file in progress and
        # the last 60 memory lines
        for name, last, every in (('scan', 'last scanned', 500), ('art', 'last art', 50)):
            note_file, note_log = r/f'tmp/q2-{name}-file', r/f'tmp/q2-{name}.log'
            note_file.write_text('/mnt/mmc/Music/a.opus\n')
            note_log.write_text(''.join(f'{n * every} {91000 + n} /mnt/mmc/{n}.opus\n' for n in range(1, 71)))
            out, cp = logged(137, False)
            assert f'== {last}\n/mnt/mmc/Music/a.opus\n' in out
            lines = out.split(f'== {name}\n')[1].split('== ')[0].splitlines()
            assert len(lines) == 60 and lines[0].startswith(f'{11 * every} 91011 ') and lines[-1] == f'{70 * every} 91070 /mnt/mmc/70.opus'
            note_file.unlink(); note_log.unlink()
            out, cp = logged(137, False)
            assert f'== {last}' not in out and f'== {name}\n' not in out
        # demo's stderr (build.py BOOT_HOOK): kept in RAM across its runs, its last 60 lines end the crash log; the
        # once-a-minute cap (one pass here while {r}/minute exists) empties it past 512 KB and leaves a smaller one alone
        err, minute, noise = r/'tmp/q2-demo.err', r/'minute', ''.join(f'err {i}\n' for i in range(1, 71))
        exe('release/bin/demo', 'i=0; while [ $i -lt 70 ]; do i=$((i+1)); echo "err $i" >&2; done; ' + demo)
        err.unlink(missing_ok=True); out, cp = logged(137, False)
        assert (r/'fatal-signals').read_text() == '1\n'  # the kernel logs a fatal signal's registers, for the dmesg tail
        assert {p.name: p.read_text() for p in r.glob('vm-*')} == {
            'vm-dirty_background_bytes': '2097152\n', 'vm-dirty_bytes': '8388608\n', 'vm-watermark_boost_factor': '0\n'}
        lines = out.split('== stderr\n')[1].splitlines()
        assert len(lines) == 60 and lines[0] == 'err 11' and lines[-1] == 'err 70' and err.read_text() == noise
        out, cp = logged(137, False)
        assert err.read_text() == noise * 2 and out.split('== stderr\n')[1].splitlines() == lines  # appended across demo's runs
        err.write_bytes(b'x' * 524289); minute.write_text(''); boot(True, False, status=0)
        assert not minute.exists() and err.read_text() == noise  # past the cap: emptied before demo ran again
        err.write_bytes(b'x' * 524288); minute.write_text(''); boot(True, False, status=0)
        assert not minute.exists() and err.read_bytes() == b'x' * 524288 + noise.encode()  # at the cap: kept
        exe('release/bin/demo', demo); err.unlink(); out, cp = logged(137, False)
        assert out.endswith('== stderr\n') and err.read_text() == ''  # the shell makes the file as demo starts: an empty section says so
        # a web address, a stream's that didn't open say, can hold a login: the log keeps none
        exe('release/bin/demo', "echo 'Failed to open http://h/stream?u=me&t=SECRET.' >&2; " + demo); err.unlink(); out, cp = logged(137, False)
        assert out.endswith('== stderr\nFailed to open http://...\n') and 'SECRET' in err.read_text()
        exe('release/bin/demo', demo)
        err.unlink()
        # an OOM kill (5.10's wording) whose task dump is longer than the 200-line tail: its own lines, from all of
        # dmesg (a stand-in on PATH) go ahead of the tail
        head = '[  900.100000] demo invoked oom-killer: gfp_mask=0x100cca(GFP_HIGHUSER_MOVABLE), order=0, oom_score_adj=0'
        dump = [f'[  900.2{n:05}] [{300 + n:7}]     0 {300 + n:7}     2000      500    16384        0             0 task{n}' for n in range(250)]
        kill = ('[  900.300000] Out of memory: Killed process 300 (demo) total-vm:150000kB, anon-rss:92000kB, file-rss:1000kB, '
                'shmem-rss:0kB, UID:0 pgtables:120kB oom_score_adj:0')
        summary = ('[  900.290000] oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,mems_allowed=0,'
                   'global_oom,task_memcg=/,task=demo,pid=300,uid=0')
        reap = '[  900.400000] oom_reaper: reaped process 300 (demo), now anon-rss:0kB, file-rss:0kB, shmem-rss:0kB'
        (r/'dmesg').write_text('\n'.join([head, *dump, summary, kill, reap]) + '\n'); exe('bin/dmesg', f'cat {r}/dmesg')
        out, cp = logged(137, False)
        assert '== oom\n' in out
        oom, tail = out.split('== oom\n')[1].split('== dmesg\n')
        assert oom == f'{head}\n{summary}\n{kill}\n{reap}\n' and head not in tail and kill in tail
        (r/'bin/dmesg').unlink(); (r/'dmesg').unlink()
        # /mnt/data/q2-state (system.c state_poll) still there at boot: the last session ended in a forced
        # restart, or the battery. It goes into q2-crash.log, a new one that says so or the crash's, and goes.
        state, line = r/'mnt/data/q2-state', 'screen:off power:suspending cable:out battery:57 play:paused out:jack\n'
        state.write_text(line); out, cp = logged(0, False)
        assert 'did not end' in out and '== last state' in out and line in out and not state.exists() and cp is False
        # a Coverflow open that never finished (coverflow.c cf_trace) goes in after the state, and goes
        trace = r/'mnt/data/q2-cf-trace'
        state.write_text(line); trace.write_text('start albums=0 0 ms\nstaged albums=20000 900 ms\n'); out, cp = logged(0, False)
        assert '== last state' in out and out.endswith('== cover flow\nstart albums=0 0 ms\nstaged albums=20000 900 ms\n') and not trace.exists()
        trace.write_text('stale\n'); out, cp = logged(0, False)
        assert out is False and not trace.exists()  # no forced restart: dropped, not reported
        # the UI loop's stall record (system.c stall_write) goes in last, and goes
        stall, record = r/'mnt/data/q2-stall', 'age 20000 ms\ntoasts 1\nstate D\nwchan wait_on_page_bit_common\n'
        state.write_text(line); trace.write_text('start albums=0 0 ms\n'); stall.write_text(record); out, cp = logged(0, False)
        assert out.endswith('== cover flow\nstart albums=0 0 ms\n== stall\n' + record) and not stall.exists() and not trace.exists()
        state.write_text(line); stall.write_text(record); out, cp = logged(0, False)
        assert out.endswith(line + '== stall\n' + record) and '== cover flow' not in out and not stall.exists()
        stall.write_text('stale\n'); out, cp = logged(0, False)
        assert out is False and not stall.exists()  # no forced restart: dropped, not reported
        for f in (crash, copy): f.unlink(missing_ok=True)
        crash.write_text('== demo exit 137\n'); state.write_text(line); boot(True, False, status=0)
        assert crash.read_text().startswith('== demo exit 137\n== last state\n') and line in crash.read_text() and not state.exists()
        for f in (crash, copy): f.unlink(missing_ok=True)
        # the wheel's stale-press notes (input_gates.c stale_note): a release build leaves them alone, and a --dev one
        # takes them to the card, appended, on their own
        assert 'wheel' not in script
        wheel, wcopy = r/'mnt/data/q2-wheel.log', r/'mnt/mmc/q2-wheel.log'
        script = host(BOOT_HOOK[1].replace(*WHEEL_LOG_HOOK))
        wheel.write_text('== wheel: one\n'); mounts.write_text(''); boot(True, False, status=0)
        assert wheel.exists() and not wcopy.exists() and not copy.exists()  # no card: kept
        mounts.write_text(f'/dev/mmcblk0p1 {r}/mnt/mmc vfat rw 0 0\n'); wcopy.write_text('== wheel: earlier\n'); boot(True, False, status=0)
        assert wcopy.read_text() == '== wheel: earlier\n== wheel: one\n' and not wheel.exists() and not copy.exists()
        wheel.write_text('== wheel: two\n'); crash.write_text('== demo exit 137\n'); boot(True, False, status=0)
        assert wcopy.read_text().endswith('== wheel: two\n') and copy.read_text() == '== demo exit 137\n' and not wheel.exists() and not crash.exists()
        wcopy.write_bytes(b'x' * 262144); wheel.write_text('== wheel: three\n'); boot(True, False, status=0)
        assert wcopy.stat().st_size == 262144 and not wheel.exists()  # the card's file stops growing
        wcopy.write_bytes(b'x' * 262143); wheel.write_text('== wheel: four\n'); boot(True, False, status=0)
        assert wcopy.read_bytes().endswith(b'== wheel: four\n') and not wheel.exists() and not (r/'mnt/data/q2-wheel.log.m').exists()
        for f in (crash, copy, wheel, wcopy): f.unlink(missing_ok=True)
        # a release build mounts nothing for its log; a --dev one links q2-demo.log into a tmpfs of its own (LOG_HOOK),
        # and with the mount refused keeps /tmp's file as before. The crash log's tail reads it either way
        assert 'q2-log' not in BOOT_HOOK[1].decode()
        script, dlog, capped = host(BOOT_HOOK[1].replace(*LOG_HOOK)), r/'tmp/q2-demo.log', r/'tmp/q2-log/demo.log'
        exe('bin/capfs', f'[ -f {r}/capfs-ok ]'); exe('release/bin/demo', 'echo "out 1"; ' + demo)
        out, cp = logged(137, False)
        assert not dlog.is_symlink() and dlog.read_text() == 'out 1\n' and out.endswith('== q2-demo.log\nout 1\n')
        dlog.unlink(); shutil.rmtree(r/'tmp/q2-log'); (r/'capfs-ok').write_text('')
        out, cp = logged(137, False)
        assert dlog.is_symlink() and capped.read_text() == 'out 1\n' and out.endswith('== q2-demo.log\nout 1\n')
        out, cp = logged(137, False)  # a second start's mkdir fails: the link stays, nothing else is made
        assert dlog.is_symlink() and capped.read_text() == 'out 1\n' * 2
        exe('release/bin/demo', demo); dlog.unlink(); shutil.rmtree(r/'tmp/q2-log'); (r/'capfs-ok').unlink(); crash.unlink(missing_ok=True)
    print('Dual boot: Q2 Pod unless Boot to names a takeover app, one-session Q2 Pod, card fallback, takeover apps by id and Wi-Fi off before an app passed.')
boot_check()

def logo_check():
    """S11logo_display_shell's splash choice (build.py LOGO_HOOK) under the host sh."""
    import subprocess, tempfile, pathlib
    from build import LOGO_HOOK, LOGO, LOGO_LIGHT, TIMEZONES, BOOT_PICK
    with tempfile.TemporaryDirectory(prefix='q2-logo-') as tmp:
        tmp = pathlib.Path(tmp)
        user, config, dark, light = tmp/'boot-logo.jpg', tmp/'config.ini', tmp/'logo.jpg', tmp/'logo-light.jpg'
        pick = tmp/'q2pod-theme.pick'
        script = (LOGO_HOOK[1].decode().replace('/mnt/data/', str(tmp) + '/')
                  .replace('/'+LOGO_LIGHT, str(light)).replace('/'+LOGO, str(dark)).replace('display_logo', 'echo'))
        def shown(): return subprocess.run(['sh', '-c', script], check=True, capture_output=True, text=True).stdout.strip()
        def at(hhmm): return subprocess.run(['sh', '-c', script.replace('$(TZ=$z date +%H%M)', hhmm)], check=True, capture_output=True, text=True).stdout.strip()
        assert shown() == str(dark)  # no card logo, no config: the built-in splash
        config.write_text('[IPOD]\nLIGHT=1\n')
        assert shown() == str(dark)  # Light Mode, but no light twin (custom --logo)
        light.write_bytes(b'')
        assert shown() == str(light)
        pick.write_text('q2theme 1\nboot dark\nend\n')
        assert shown() == str(light)  # a reset cleared THEME_ID
        config.write_text('[IPOD]\nTHEME_ID=night\nLIGHT=1\n')
        assert shown() == str(dark)
        user.write_bytes(b'')
        assert shown() == str(user)
        user.unlink()
        pick.write_bytes(b'q2theme 1\r\nboot dark\r\nend\r\n')
        config.write_text('[IPOD]\nTHEME_ID=night\nLIGHT=2\nLIGHTFROM=0\nLIGHTUNTIL=2359\n')
        assert at('1200') == str(dark)
        # A standalone half can outlive its partner's move to a combined download.
        pick.write_bytes(b'q2theme 1\r\npair day\r\ncolor bg #1C1c1E\r\nend\r\n')
        assert at('1200') == str(dark)
        config.write_text('[IPOD]\nTHEME_ID=night\nLIGHT=1\n')
        assert shown() == str(dark)
        pair = tmp/'q2pod-theme.pick.pair'
        pair.write_text('q2theme 1\npair night\ncolor bg #fafafa\nend\n')
        assert shown() == str(light)
        pick.write_text('q2theme 1\nbundle night\ncolor bg #101010\nend\n')
        pair.write_text('q2theme 1\nbundle night\ncolor bg #fafafa\nend\n')
        assert shown() == str(light)
        pair.unlink()
        config.write_text('[IPOD]\nLIGHT=1\n')
        assert shown() == str(light)  # a reset left a copy without a selected theme
        config.write_text('[IPOD]\nTHEME_ID=day\nLIGHT=0\n')
        pick.write_text('q2theme 1\ncolor bg #000000\ncolor bg #7d7d7d\ncolor bg #123\nend\n')
        assert shown() == str(light)  # last well-formed background, exactly at the light threshold
        pick.write_text('q2theme 1\ncolor bg #ffffff\nboot dark\nend\n')
        assert shown() == str(dark)
        pick.unlink()
        config.write_text('[IPOD]\nLIGHT=0\nBACKLIGHT=1\n')
        assert shown() == str(dark)
        user.write_bytes(b'')
        config.write_text('[IPOD]\nLIGHT=1\n')
        assert shown() == str(user)  # the card's logo wins in either mode
        mark = tmp/pathlib.Path(BOOT_PICK).name
        image, clip = pathlib.Path(f'{mark}-a.jpg'), pathlib.Path(f'{mark}-a.mp4')
        image.write_bytes(b'picture')
        assert shown() == str(user)  # incomplete pick
        mark.write_text('a\nsky.jpg')
        assert shown() == str(image)
        config.write_text('REDUCEMOTION=1\n')
        assert shown() == str(image)  # stills stay visible
        clip.write_bytes(b'clip')
        mark.write_text('a\nwave.mp4')
        assert shown() == str(user)  # skip the first frame too
        config.write_text('REDUCEMOTION=0\n')
        assert shown() == str(image)
        image.unlink()
        assert shown() == str(user)
        mark.unlink()

        user.unlink()
        config.write_text('[IPOD]\nLIGHT=2\n')  # Auto: light from 07:00 to 18:59 by the clock
        assert at('0659') == str(dark) and at('0700') == str(light) and at('1859') == str(light) and at('1900') == str(dark)
        config.write_text('[IPOD]\nLIGHT=2\nLIGHTFROM=805\nLIGHTUNTIL=1630\n')
        assert at('0804') == str(dark) and at('0805') == str(light) and at('1629') == str(light) and at('1630') == str(dark)
        config.write_text('[IPOD]\nLIGHT=2\nLIGHTFROM=2215\nLIGHTUNTIL=545\n')
        assert at('2215') == str(light) and at('0000') == str(light) and at('0545') == str(dark)
        config.write_text('[IPOD]\nLIGHT=2\nLIGHTFROM=0\nLIGHTUNTIL=0\n')
        assert at('0000') == str(dark) and at('1200') == str(dark)
        config.write_text('[IPOD]\nLIGHT=2\nLIGHTFROM=7:30\nLIGHTUNTIL=2360\n')
        assert at('0659') == str(dark) and at('0700') == str(light) and at('1900') == str(dark)
        # Only the saved zone's TZ gets a light hour
        for i, (_, zone) in enumerate(TIMEZONES):
            config.write_text(f'[SYSSET]\nTIMEZONE={i}\n[IPOD]\nLIGHT=2\n')
            fake = f'''date() {{ [ "$TZ" = '{zone}' ] && echo 1200 || echo 2200; }}; '''
            assert subprocess.run(['sh', '-c', fake + script], check=True, capture_output=True, text=True).stdout.strip() == str(light), zone
        # No saved zone, or one past the list: stock's default, as the player reads it (config_init)
        for text in ('[IPOD]\nLIGHT=2\n', f'[SYSSET]\nTIMEZONE={len(TIMEZONES)}\n[IPOD]\nLIGHT=2\n'):
            config.write_text(text)
            fake = f'''date() {{ [ "$TZ" = '{TIMEZONES[22][1]}' ] && echo 1200 || echo 2200; }}; '''
            assert subprocess.run(['sh', '-c', fake + script], check=True, capture_output=True, text=True).stdout.strip() == str(light)
    print('Boot logo: the saved card logo, else the light splash under Light Mode, else the built-in one, passed.')
logo_check()

def mount_check():
    """q2mount (build.py Q2MOUNT_SH) and the mdev script's line before stock's under the host sh, ntfs-3g and mount
    stand-ins on PATH: the card for APP_UID, else as stock mounts it, and a failure that leaves stock's lines to run."""
    import os, subprocess, tempfile, pathlib
    from build import Q2MOUNT_SH, SD_MOUNT_HOOK, APP_UID
    with tempfile.TemporaryDirectory(prefix='q2-mount-') as tmp:
        tmp = pathlib.Path(tmp)
        (tmp/'bin').mkdir()
        log = tmp/'log'
        for name, takes in (('ntfs-3g', '$NTFS'), ('mount', '$FAT')):  # the card's kind; OPT=0: the driver refuses -o
            (tmp/'bin'/name).write_text(f'#!/bin/sh\necho "{name} $*" >> {log}\n[ "$1" = -o ] && [ "$OPT" = 0 ] && exit 1\n[ "{takes}" = 1 ]\n')
            (tmp/'bin'/name).chmod(0o755)
        parts = tmp/'partitions'  # /proc/partitions: one partition, as most cards
        parts.write_text('major minor  #blocks  name\n\n 179        0  62367744 mmcblk0\n 179        1  62351360 mmcblk0p1\n')
        (tmp/'q2mount').write_bytes(Q2MOUNT_SH.replace(b'/proc/partitions', str(parts).encode()))
        (tmp/'q2mount').chmod(0o755)
        def mounted(script, **card):
            log.write_text('')
            env = {**os.environ, 'PATH': f'{tmp}/bin:{os.environ["PATH"]}', 'NTFS': '0', 'FAT': '0', 'OPT': '1', **card}
            status = subprocess.run(['sh', '-c', script], env=env).returncode
            return status, log.read_text().splitlines()
        o, dev = f'-o uid={APP_UID},gid={APP_UID}', '/dev/mmcblk0p1'
        q2mount = f'{tmp}/q2mount {dev}'
        assert mounted(q2mount, NTFS='1') == (0, [f'ntfs-3g {o} {dev} /mnt/mmc'])
        assert mounted(q2mount, NTFS='1', OPT='0') == (0, [f'ntfs-3g {o} {dev} /mnt/mmc', f'ntfs-3g {dev} /mnt/mmc'])
        assert mounted(q2mount, FAT='1') == (0, [f'ntfs-3g {o} {dev} /mnt/mmc', f'ntfs-3g {dev} /mnt/mmc', f'mount {o} {dev} /mnt/mmc'])
        assert mounted(q2mount, FAT='1', OPT='0')[1][-2:] == [f'mount {o} {dev} /mnt/mmc', f'mount {dev} /mnt/mmc']
        status, tried = mounted(q2mount)  # nothing mounts: nonzero, so stock's own lines run after it
        assert status and len(tried) == 4
        # The mdev script's add: q2mount, then stock's ntfs-3g and mount only if it failed, its $? the ntfs-3g's
        stock = '\tntfs-3g /dev/$MDEV /mnt/mmc\n\tif [ $? -ne 0 ];then\n\t\tmount /dev/$MDEV /mnt/mmc\n\tfi\n'
        hooked = 'MDEV=mmcblk0p1\n' + stock.replace(*(h.decode() for h in SD_MOUNT_HOOK)).replace('/usr/bin/q2mount', f'{tmp}/q2mount')
        assert mounted(hooked, FAT='1')[1] == mounted(q2mount, FAT='1')[1]  # q2mount mounted it: stock's lines don't run
        # A Mac's GUID card: its 200 MB EFI partition is passed over with success, so stock's lines don't mount it
        # either; the volume and the whole card are mounted as before, and a list awk can't read passes nothing over
        parts.write_text('major minor  #blocks  name\n\n 179        0 2147483648 mmcblk0\n'
                         ' 179        1    204800 mmcblk0p1\n 179        2 2147245056 mmcblk0p2\n')
        assert mounted(q2mount, FAT='1') == mounted(hooked, FAT='1') == (0, [])
        assert mounted(f'{tmp}/q2mount /dev/mmcblk0p2', NTFS='1') == (0, [f'ntfs-3g {o} /dev/mmcblk0p2 /mnt/mmc'])
        assert mounted(f'{tmp}/q2mount /dev/mmcblk0', NTFS='1') == (0, [f'ntfs-3g {o} /dev/mmcblk0 /mnt/mmc'])
        parts.unlink()
        assert mounted(q2mount, NTFS='1') == (0, [f'ntfs-3g {o} {dev} /mnt/mmc'])
        (tmp/'q2mount').write_text('#!/bin/sh\nexit 1\n')  # one that can't mount: stock's lines, as before
        assert mounted(hooked, FAT='1')[1] == [f'ntfs-3g {dev} /mnt/mmc', f'mount {dev} /mnt/mmc']
    print('Card mount: for the card apps\' uid, else as stock mounts it, and stock\'s own lines after a failed q2mount, passed.')
mount_check()

def row_guards(path, stock, payload):
    """Reject a changed delay slot, skipped copy or cleanup even on an otherwise matching player."""
    from mmap import ACCESS_COPY, mmap
    import build
    syms = build.symbols(path) | build.PRIVATE_FUNCTIONS
    lw = {name: 0x8f990000 | offset & 0xffff for name, offset in build.got(path, syms).items()}

    def rejects(patch, sites, *args):
        # Each trial starts from stock and copies only the pages the patch writes.
        with path.open('rb') as f:
            with mmap(f.fileno(), 0, access=ACCESS_COPY) as image:
                patch(image, lw, *args)
            for site in sites:
                with mmap(f.fileno(), 0, access=ACCESS_COPY) as image:
                    image[build.fileoff(image, site)] ^= 1
                    try:
                        patch(image, lw, *args)
                    except ValueError as error:
                        assert 'unexpected' in str(error)
                    else:
                        raise AssertionError(f'{patch.__name__} accepted changed instruction at {site:#x}')

    sort_sites = [build.word(stock, build.GP - 32736) - 1180]  # snprintf's "%s"
    for at in build.CUE_SORT_PATHS:
        sort_sites.extend(range(at, at + 156, 4))
    for start, _, _, _, key, jp in build.SORT_DIGITS:
        setup = start - (264 if key == 'title' else 160)
        sort_sites.extend(range(setup, start, 4))
        sort_sites.extend(setup - d for d in ((4,) if key == 'folder' else (92, 68, 64, 60, 56)))
        sort_sites.extend(range(start, start + (352 if key == 'folder' and not jp else 348), 4))
    rejects(build.patch_sort_digits, sort_sites, syms, payload)
    kana = syms['tools_fix_kana_combining_marks']
    rejects(build.check_kana, [*range(kana, kana + 0x10c, 4), 0x5dcaa0, 0x5dcaa4], syms)
    _, delete, table = build.PINYIN_APPENDS
    rejects(build.patch_pinyin, [*range(syms['utf8_to_pinyin'] + 24, delete + 104, 4),
                                 *range(table, table + 72, 4)], syms)
    # Every old release through the flags, including delay slots in skipped copies.
    deque = [*range(0x5ca104, 0x5ca558, 4), *range(0x5c9ef4, 0x5c9fe8, 4)]
    for size, at, release, *_ in build.QUEUE_ROWS:
        deque.extend(range(size, size + 24, 4))
        deque.extend(range(at - 32, release + 20, 4))  # both lookups through selection and the loop delay slot
    rejects(build.patch_deque_strings, deque)
    library = []
    for start, _, release, _, columns in build.ROW_STRINGS:
        # From the row's memset load to the free's delay slot, including skipped copies.
        library.extend(range(start - (68 if columns[0] else 60), release + 8, 4))
    for at in (0x50a98c, 0x50abb8):
        library.extend(range(at, at + 44, 4))  # both ways into the album row
    rejects(build.patch_library_rows, library, payload)
    # Folder view's name copy follows the loop back. Check every skipped instruction too.
    covers = []
    for size, _, field, _, _, back, _ in build.COVER_ROWS:
        covers.extend(range(size, size + 24, 4))
        covers.extend(range(size + 72, back + (112 if field == 'REC_NAME' else 8), 4))
    rejects(build.patch_cover_rows, covers)
    suffixes = list(range(build.IMAGE_SUFFIX, build.IMAGE_SUFFIX + 32, 4))
    base = build.word(stock, build.GP - 32736)
    suffixes.extend((base + 2152, base - 1180))  # char * and %s
    for (cue, start, four), site in zip(build.LISTING_SUFFIXES, build.AUDIO_EXTENSION_CALLS, strict=True):
        suffixes.extend(range(cue - 104, cue + 172, 4))
        suffixes.extend(range(start, site + 28, 4))
        suffixes.extend(range(four, four + 28, 4))
    rejects(build.patch_listing_suffixes, suffixes, payload)
    cues = [build.word(stock, build.GP - 32736) - 1180]
    for scan, (setup, size, step) in enumerate(build.CUE_MATCHES):
        cues.extend(range(setup, setup + (12 if scan else 16), 4))
        cues.extend(range(size, step + 124, 4))  # search, copy, erase and both iterator loops
    rejects(build.patch_cue_matches, cues, payload)
    listing = [build.word(stock, build.GP - 32736) - 18096]
    listing.extend(range(build.DIRECTORY_BUFFER, build.DIRECTORY_BUFFER + 20, 4))
    listing.extend(range(build.DIRECTORY_FREE - 60, build.DIRECTORY_FREE + 16, 4))
    listing.extend((0x5d92b0, 0x5d92b4, *range(0x5d9428, 0x5d9454, 4)))
    loop, start, release, song = build.SCAN_STRINGS
    listing.extend(range(loop, loop + 28, 4))  # readdir through the name address
    listing.extend(range(start, release + 16, 4))
    listing.extend(range(song, song + 36, 4))
    listing.extend(range(build.M3U_STRINGS[0], build.M3U_STRINGS[-1] + 16, 4))
    for name, _, path_copy, _ in build.DIRECTORY_STRINGS:
        listing.extend(range(name - 28, path_copy + 56, 4))
    rejects(build.patch_listing_strings, listing, syms, payload)

def library_queries(stock, demo):
    """V1.39's format strings in place. Its existence callback wants 18 columns and only needs one row."""
    import sqlite3
    from build import fileoff, word, QUOTE_SIZES

    # Every reader that passed strlen to toolsReplceQuote now passes its field's capacity.
    assert sum(map(len, QUOTE_SIZES.values())) == 26
    for capacity, sites in QUOTE_SIZES.items():
        for site in sites:
            assert word(demo, site) == 0x24020000 | capacity

    def query(image, address, *args):
        off = fileoff(image, address)
        return image[off:image.index(0, off)].decode() % args

    with sqlite3.connect(':memory:') as db:
        db.execute(query(stock, 0x791570, 'playlist'))
        db.executemany('insert into playlist(filename,fileurl,time,time_end,cd_num) values(?,?,?,?,?)',
                       [("it's.flac", "/m/it's.flac", 10, 20, dest) for dest in (1, 2, 1)])
        for addr, extra in ((0x791b70, ()), (0x791bc4, (1,)), (0x791bc4, (3,))):
            for cue, end in ((10, 20), (0, 20), (10, 30)):
                args = ('playlist', "it''s.flac", "/m/it''s.flac", cue, end, *extra)
                before = db.execute(query(stock, addr, *args)).fetchall()
                after = db.execute(query(demo, addr, *args)).fetchall()
                assert after == before[:1] and all(len(row) == 18 for row in after)
        count = query(demo, 0x791c74, 'playlist')
        assert db.execute(count).fetchall() == [(3,)]
        assert 'Count' in [row[1] for row in db.execute('explain ' + count)]

def deque_reads(module):
    """Exercise both V1.39 and the packed library with non-contiguous blocks and every start offset."""
    from mips import HEAP, STUBS, helpers, player, stub_calls
    u = player(module)
    w, _, _, _, cstr, call = helpers(u)
    w(0x8c80c, STUBS)  # stock's strcmp
    stub_calls(u, [STUBS], lambda _, a, b, *_args: int(cstr(a) != cstr(b)))
    d, typ, slots = HEAP, HEAP + 0x200, HEAP + 0x400
    blocks = [HEAP + n * 0x2000 for n in (4, 1, 5, 3, 2)]
    w(slots, *blocks)
    w(d + 0x100, typ)
    def iterator(block, offset):
        p = blocks[block]
        return p + offset * width, p, p + 16 * width, slots + 4 * block, d, 2, 4
    for name, width in ((b'stSongInfo', 88), (b'char', 1), (b'char*', 268), (b'char**', 4)):
        w(typ, width)
        u.mem_write(typ + 4, name + b'\0')
        for first in range(17):
            w(d + 0x114, *iterator(0, first))
            for n in (0, 1, 16, 33, 64 - first):
                block, offset = divmod(first + n, 16)
                w(d + 0x130, *iterator(block, offset))
                assert call(0x391f4, d) == n
                if not offset and block:
                    w(d + 0x130, *iterator(block - 1, 16))  # same end, one past the previous block
                    assert call(0x391f4, d) == n
                for i in range(n):
                    block, row = divmod(first + i, 16)
                    p = blocks[block] + row * width
                    if name == b'char*':
                        w(p + 0x108, p + 256)
                        p += 256
                    assert call(0x3ab04, d, i) == p

def pressure_filter(module):
    """Two tslib readers in the same process. Stub malloc, parameter parsing and the raw sample count."""
    import struct
    from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_T9, UC_MIPS_REG_V0

    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32)
    u.mem_map(0, 0x40000)
    u.mem_write(0, module)
    def words(at, *values):
        u.mem_write(at, struct.pack('<%dI' % len(values), *values))
    words(0x10b7c, 0x10000)  # relocated GOT
    words(0x10ba8, 0x20000, 0x20010)
    words(0x20000, 0x03e00008, 0)
    def allocate(cpu, address, size, ctx):
        assert cpu.reg_read(UC_MIPS_REG_A0) == 36
        cpu.reg_write(UC_MIPS_REG_V0, dev)
    u.hook_add(UC_HOOK_CODE, allocate, begin=0x20000, end=0x20000)
    words(0x20010, 0x03e00008, 0x24020000)  # parse succeeds
    words(0x20020, 0x03e00008, 0x24020001)  # one raw sample in the caller's buffer
    words(0x2010c, 0x20110)
    words(0x20110, 0x20020)
    def call(pc, *args):
        for i, v in enumerate(args): u.reg_write(UC_MIPS_REG_A0+i, v)
        u.reg_write(UC_MIPS_REG_SP, 0x3fff0)
        u.reg_write(UC_MIPS_REG_T9, pc)
        u.reg_write(UC_MIPS_REG_RA, 0x30000)
        u.emu_start(pc, 0x30000, count=500)
        return u.reg_read(UC_MIPS_REG_V0)
    wheel, screen, sample = 0x21000, 0x22000, 0x23000
    for dev in (wheel, screen):
        u.mem_write(dev, b'X'*40)
        assert call(0x954, 0, 0) == dev
        assert u.mem_read(dev+12, 4) == struct.pack('<I', 0x10b64)
        words(dev+4, 0x20100)
    def read(dev, x=0, y=0):
        words(sample, x, y, int(bool(x)))
        if call(0x7dc, dev, sample, 1): return struct.unpack('<3I', u.mem_read(sample, 12))
    for first, second in ((wheel, screen), (screen, wheel)):
        assert read(first) is None
        assert read(wheel, 50) == (50, 0, 1) and read(screen, 162, 203) == (162, 203, 1)
        for dev in (first, second):
            assert read(dev) == ((50, 0, 0) if dev == wheel else (162, 203, 0))
            assert read(dev) is None  # the remote's extra BTN_TOUCH release
            assert u.mem_read(dev+36, 4) == b'XXXX'

def synclink_messages(raw, make, receive, revents, handle, state):
    """SyncLink's server in its library, its socket stood in for (a Bluetooth LE write is an argument, and revents is 0): what a phone
    sends in pieces of any size comes out as its messages, a length of 1 MiB or more is refused before memory is taken for it, and a
    connection reset right after a message keeps that one before the server's own last."""
    import struct, tempfile
    from mips import HEAP, STUBS, helpers, player, stub_calls
    with tempfile.NamedTemporaryFile() as library:
        library.write(raw), library.flush()
        listing = [line.split() for line in run('readelf', '-AW', library.name).splitlines()]
    imports = {int(s[0], 16): s[-1].split('@')[0] for s in listing if 'UND' in s and re.fullmatch('[0-9a-f]{8}', s[0])}
    u, left, cut, sizes, write = player(raw), [b''], [0], [0], HEAP + 0x1f00000
    w, r, _, _, _, call = helpers(u)
    def new(size, *_):
        sizes.append(size)
        return HEAP + 0x40000 * len(sizes)
    def recv(_, p, n, *rest):
        got, left[0] = left[0][:min(n, cut[0])], left[0][min(n, cut[0]):]
        u.mem_write(p, got)
        return len(got) or -1
    def hook(node, at, *_):
        before = r(at + 4)
        w(node, at, before), w(before, node), w(at + 4, node)
    def memset(p, c, n, _): u.mem_write(p, bytes([c]) * n); return p
    def memcpy(p, q, n, _):
        assert n <= 1 << 20, hex(n)
        u.mem_write(p, bytes(u.mem_read(q, n)))
        return p
    answers = dict(_Znwj=new, _Znaj=new, recv=recv, memset=memset, memcpy=memcpy, _ZNSt8__detail15_List_node_base7_M_hookEPS0_=hook)
    bound = {STUBS + 8 * i: answers.get(name, lambda *_: 0) for i, name in enumerate(imports.values())}
    for place, stub in zip(imports, bound): w(place, stub)
    stub_calls(u, bound, lambda at, *args: bound[at](*args) or 0)
    if not revents: u.mem_write(0x83c4, struct.pack('<2I', 0x03e00008, 0))  # ble_server_run, which waits until a phone has gone, returns
    def serve(sent, most, reset=False):
        """The messages the server has at the end, None when it closes the connection, and the most memory it asked for at once."""
        left[0], sizes[:], cut[0] = sent, [0], most
        call(make, HEAP)
        if reset:
            if revents: u.mem_write(HEAP + revents, struct.pack('<H', 9))  # POLLIN and POLLERR in one poll
            else: call(receive, HEAP, write, recv(0, write, most)), w(HEAP + 0x12c, 1)  # its thread, for this connection alone
            w(HEAP + state, 15)  # connected, 16 when not
            call(handle, HEAP)
        while left[0] and not reset:
            if revents: closed = call(receive, HEAP, 5)
            else: closed = (n := recv(0, write, most)) and call(receive, HEAP, write, n)
            if closed: return None, max(sizes)
        kept, node = [], r(HEAP)
        while node != HEAP and len(kept) < 4:
            message = r(node + 8)
            kept.append(bytes(u.mem_read(message, 12 + min(r(message + 8), 1 << 20))))
            node = r(node)
        return kept, max(sizes)
    def message(body, size=None): return struct.pack('<3I', 0, 0x101, len(body) if size is None else size) + body
    for body, pieces in (b'', (1, 5, 12, 64)), (b'x', (1, 12, 13, 64)), (bytes(range(256)) * 400, (1000, 1 << 20)):
        for piece in pieces: assert serve(message(body) * 2, piece)[0] == [message(body)] * 2, (len(body), piece)
    assert serve(message(b'', 0xfffff), 64) == ([], 0x10000b)
    for size in 0x100000, 0x7fffffff, 0x80000000, 0xfffffff3, 0xfffffff4, 0xffffffff:
        for piece in 12, 5:
            kept, most = serve(message(b'', size) + (b'' if revents else message(b'next')), piece if revents else 12)
            assert kept == (None if revents else [message(b'next')]) and most < 0x200, (hex(size), piece)
    if not revents:  # a header in two writes
        for size in 0x100000, 0xffffffff: assert serve(message(b'', size), 7) == ([], 0x18), hex(size)
    first, last = serve(message(b''), 64, reset=True)[0]  # the server's own has a kind, 2, after a word that Bluetooth's leaves as it finds it
    assert first == message(b'') and last[4:] == struct.pack('<2I', 2, 0)

def aic_clocks(module):
    """Run the packaged aic_startup and aic_shutdown with the kernel clock calls recorded."""
    import struct
    from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0

    text, data, dai, stream = 0x10000, 0x20000, 0x30000, 0x31000
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32)
    u.mem_map(text, 0x50000)
    u.mem_write(text, module[0x70:0x70+0x2330])
    # V1.39 .rel.text. Resolve the HI16 and LO16 of each clock call and aic_datas.
    rate, prepare, enable, disable, unprepare = range(0x40000, 0x40050, 16)
    symbols = {139: rate, 146: prepare, 153: data, 181: disable, 192: enable, 196: unprepare}
    for off, info in struct.iter_unpack('<II', module[0x4d58:0x5db0]):
        if (0x540 <= off < 0x5cc or 0x13c0 <= off < 0x1574) and info >> 8 in symbols:
            base = symbols[info >> 8]
            u.mem_write(text+off, struct.pack('<H', {5: base >> 16, 6: base & 0xffff}[info & 255]))
    calls = []
    def call(cpu, address, size, ctx):
        calls.append((address, cpu.reg_read(UC_MIPS_REG_A0)))
        cpu.reg_write(UC_MIPS_REG_V0, -5 if calls[-1] == fail else 0)
        cpu.reg_write(UC_MIPS_REG_A0, 0)  # caller-saved
    for address in (rate, prepare, enable, disable, unprepare):
        u.mem_write(address, struct.pack('<II', 0x03e00008, 0))  # jr ra; nop
        u.hook_add(UC_HOOK_CODE, call, begin=address, end=address)
    def run(entry):
        u.reg_write(UC_MIPS_REG_A0, stream)
        u.reg_write(UC_MIPS_REG_A1, dai)
        u.reg_write(UC_MIPS_REG_RA, 0x50000)
        u.reg_write(UC_MIPS_REG_SP, 0x5fff0)
        u.emu_start(text+entry, 0x50000, count=300)
        assert u.reg_read(UC_MIPS_REG_SP) == 0x5fff0
        return u.reg_read(UC_MIPS_REG_V0)
    gate, rx, tx = 1, 2, 3
    u.mem_write(dai+4, struct.pack('<I', 1))
    u.mem_write(data+256+212, struct.pack('<3I', gate, rx, tx))
    for direction, clk in enumerate((tx, rx)):
        u.mem_write(stream+48, struct.pack('<I', direction))
        take = [(prepare, clk), (enable, clk), (prepare, gate), (enable, gate)]
        drop = [(disable, clk), (unprepare, clk)]
        fail = None
        for freq in (0, 44100):
            # Stock changes rate on playback with sys_freq set, capture with it clear.
            u.mem_write(data+256+232+16*direction, struct.pack('<I', freq))
            before = [(rate, clk)] if bool(freq) != direction else []
            calls.clear()
            assert run(0x13c0) == 0
            assert calls == before + take
            calls.clear()
            run(0x540)
            assert calls == [(disable, gate), (unprepare, gate)] + drop
        u.mem_write(data+256+232+16*direction, struct.pack('<I', direction))
        for i, cleanup in enumerate(([], [(unprepare, clk)], drop, [(unprepare, gate)] + drop)):
            fail = take[i]
            calls.clear()
            assert run(0x13c0) == 0xfffffffb  # -EIO
            assert calls == take[:i+1] + cleanup

def msc_remove(module):
    """Run the packaged sdhci_ingenic_remove on a slot off and on the driver's list, with the kernel's calls recorded and
    the host's memory gone at sdhci_free_host."""
    import struct
    from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0

    text, pdev, host, pdata, pins, head, other = 0x10000, 0x20000, 0x30000, 0x40000, 0x41000, 0x42000, 0x43000
    calls_at, end = 0x50000, 0x5f000
    names = {404: 'clk_put', 420: 'sdhci_remove_host', 411: 'autosuspend', 414: 'pm_disable', 409: 'clk_disable',
             422: 'clk_unprepare', 393: 'sdhci_free_host', 354: 'free_irq', 368: 'gpio_free'}
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32)
    u.mem_map(text, 0x60000)
    u.mem_write(text, module[0x70:0x70+0x1a00])
    seen = {}
    for i, (off, info) in enumerate(struct.iter_unpack('<II', module[0x8790:0x9490])):
        if 0x1a8 <= off < 0x360 and info & 255:
            at = calls_at + 16*(info >> 8)
            seen.setdefault(info >> 8, []).append(info & 255)
            u.mem_write(text+off, struct.pack('<H', {5: at >> 16, 6: at & 0xffff}[info & 255]))
    assert set(seen) == set(names) and all(v[-1] == 6 for v in seen.values())  # each symbol's HI16s are closed by a LO16
    calls = []
    def call(cpu, address, size, ctx):
        name = names[(address-calls_at)//16]
        calls.append((name, cpu.reg_read(UC_MIPS_REG_A0)))
        if name == 'sdhci_free_host': cpu.mem_write(host, b'\xa5'*0x300)
        for reg in range(UC_MIPS_REG_V0, UC_MIPS_REG_V0+14): cpu.reg_write(reg, 0xdeadbeef)  # caller-saved: v0 to t7
    for n in names:
        u.mem_write(calls_at+16*n, struct.pack('<II', 0x03e00008, 0))
        u.hook_add(UC_HOOK_CODE, call, begin=calls_at+16*n, end=calls_at+16*n)
    def word(at): return struct.unpack('<I', u.mem_read(at, 4))[0]
    def run(listed, gpios):
        """remove, the slot between other and head on the list or on none."""
        calls.clear()
        u.mem_write(host, bytes(0x300))
        node = host+0x214
        u.mem_write(host+0x210, struct.pack('<I', pdata))
        u.mem_write(host+0x21c, struct.pack('<I', 0x77))  # clk_cgu
        for a, b in ([(head, node), (node, other), (other, head)] if listed else [(head, other), (other, head)]):
            u.mem_write(a, struct.pack('<I', b))
            u.mem_write(b+4, struct.pack('<I', a))
        u.mem_write(pdata+0x28, struct.pack('<I', pins))
        u.mem_write(pins, b''.join(struct.pack('<hh', n, 1) for n in gpios))
        u.mem_write(pdev+0x50, struct.pack('<I', host))
        u.reg_write(UC_MIPS_REG_A0, pdev)
        u.reg_write(UC_MIPS_REG_RA, end)
        u.reg_write(UC_MIPS_REG_SP, 0x5eff0)
        u.emu_start(text+0x1a8, end, count=400)
        assert u.reg_read(UC_MIPS_REG_SP) == 0x5eff0 and u.reg_read(UC_MIPS_REG_V0) == 0 == word(pdev+0x50)
        assert (word(head), word(head+4), word(other), word(other+4)) == (other, other, head, head)
        assert u.mem_read(host, 0x300) == b'\xa5'*0x300  # nothing written to the freed host
        assert calls[:6] == [('sdhci_remove_host', host), ('autosuspend', pdev+16), ('pm_disable', pdev+16),
                             ('clk_disable', 0x77), ('clk_unprepare', 0x77), ('sdhci_free_host', host)]
        return calls[6:]
    assert run(True, (-1, -1, -1, -1)) == []  # MSC1, the radio's
    assert run(False, (-1, -1, 12, -1)) == [('gpio_free', 12)]  # MSC2, the card's: its power pin
    assert run(False, (1, 2, 3, 4)) == [('gpio_free', n) for n in (1, 2, 3, 4)]

def airplay_machine(program, answers):
    """The packaged AirPlay receiver, ready to run a part of: its registers and memory, and run(start, *stops), the address it came to.

    answers: {a call, by its place from gp or its own address: its stand-in, given a0 to a3}.
    """
    from unicorn import UC_HOOK_CODE, mips_const
    from mips import player, stub_calls, word, STACK
    u, gp, sp = player(program), 0x432250, STACK-0x1000
    for i, (place, answer) in enumerate(answers.items()):
        at = place if place > 0 else 0x2800000 + 8*i
        if place < 0:
            word(u, gp+place, at)
        stub_calls(u, [at], lambda _, *args, answer=answer: answer(*args))
    def reg(name, value=None):
        which = getattr(mips_const, 'UC_MIPS_REG_' + name)
        return u.reg_read(which) if value is None else u.reg_write(which, value & 0xffffffff)
    for slot in (0x10, 0x18, 0x20):  # where its functions keep gp
        word(u, sp+slot, gp)
    def run(start, *stops):
        reg('GP', gp), reg('SP', sp)
        hooks = [u.hook_add(UC_HOOK_CODE, lambda u, *_: u.emu_stop(), None, at, at) for at in stops]
        u.emu_start(start, 0, count=200000)
        for hook in hooks:
            u.hook_del(hook)
        assert reg('PC') in stops, hex(reg('PC'))
        return reg('PC')
    return u, reg, run

def airplay_items(program):
    """Run the packaged AirPlay receiver's loop over a sender's song information, its calls stood in for."""
    import struct
    from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_S5, UC_MIPS_REG_SP, UC_MIPS_REG_V0

    text, data, message, frame, got, heap, calls = 0x400000, 0x500000, 0x501000, 0x502000, 0x510000, 0x520000, 0x5f0000
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32)
    u.mem_map(text, 0x20000)
    u.mem_write(text, program[:0x19850])
    u.mem_map(data, 0x100000)
    u.mem_write(frame+0x10, struct.pack('<I', got))  # the saved gp
    libc = {-0x7c44: 'malloc', -0x7c88: 'strncpy', -0x7d08: 'free'}
    for i, slot in enumerate(libc):
        u.mem_write(got+slot, struct.pack('<I', calls+16*i))
    names = {**{calls+16*i: name for i, name in enumerate(libc.values())}, 0x407b90: 'debug', 0x408a90: 'metadata_set'}
    reg, kept, end, done = u.reg_read, [], [0], 0x408cb0  # metadata_write, after the loop
    def call(cpu, address, size, ctx):
        a0, a1, a2 = reg(UC_MIPS_REG_A0), reg(UC_MIPS_REG_A1), reg(UC_MIPS_REG_A2)
        name, result = names[address], 0
        if name == 'malloc':
            result = heap if a0 <= 0x10000 else 0
        elif name == 'strncpy':
            assert a1+a2 <= end[0], 'read past what was sent'
            cpu.mem_write(a0, bytes(cpu.mem_read(a1, a2)))
            result = a0
        elif name == 'metadata_set':
            kept.append(bytes(cpu.mem_read(a1, 64)).split(b'\0')[0])
        cpu.reg_write(UC_MIPS_REG_V0, result)
        cpu.reg_write(UC_MIPS_REG_PC, reg(UC_MIPS_REG_RA))
    for at in names:
        u.hook_add(UC_HOOK_CODE, call, begin=at, end=at)
    def run(*items):
        sent = b''.join(items)
        sent = b'mlit' + struct.pack('>I', len(sent)) + sent
        kept.clear()
        u.mem_write(data, sent)
        end[0] = data + len(sent)
        u.mem_write(message+0x84, struct.pack('<II', len(sent), data))
        u.reg_write(UC_MIPS_REG_S5, message)
        u.reg_write(UC_MIPS_REG_SP, frame)
        u.emu_start(text+0x4fc0, done, count=4000)
        assert reg(UC_MIPS_REG_PC) == done
        return kept[:]
    item = lambda name, value, size=None: name + struct.pack('>I', len(value) if size is None else size) + value
    song = item(b'minm', b'Song'), item(b'asar', b'Arty')
    assert run(*song) == [b'Song', b'Arty']
    assert run(*song, item(b'asal', b'')) == [b'Song', b'Arty', b'']  # it ends where the information does
    for size in (5, 1 << 24, 0x7fffffff, 0xfffffff8, 0xffffffff):
        assert run(*song, item(b'asal', b'Last', size)) == [b'Song', b'Arty'], size
    for n in range(1, 8):
        assert run(*song, item(b'asal', b'')[:n]) == [b'Song', b'Arty']  # a header cut short
    for n in range(1, 4):
        assert run(item(b'minm', b'A'*n), song[1]) == [b'A'*n, b'Arty']  # next header unaligned

def airplay_requests(stock, program):
    """A request's lines, its length and its Apple-Challenge are read no further than what arrived, and good ones as stock reads them."""
    from unicorn import UC_HOOK_MEM_READ
    from mips import HEAP, STACK, word
    text = HEAP+0x1000
    def body(image, start, end, first, registers, sent):
        """The lines a body is read as, after which stock's memory holds a line end, and whether the byte after it was read."""
        found, past = [], []
        def strncmp(line, _, n, *rest):
            if n == first:
                found.append(bytes(u.mem_read(line, 64)).split(b'\0')[0])
            return 1
        u, reg, run = airplay_machine(image, {-0x7d18: strncmp, -0x7c48: lambda *_: 0, 0x407b90: lambda *_: 0})
        u.mem_write(text, sent + b'\nafter\n')
        u.hook_add(UC_HOOK_MEM_READ, lambda *a: past.append(a[2]), None, text+len(sent), text+len(sent)+16)
        for name, value in zip(registers, (text, len(sent))):
            reg(name, value)
        run(start, end)
        return found, past
    announce, parameter = (0x404638, 0x404718, 7, ('FP', 'S7')), (0x4053ac, 0x405130, 8, ('FP', 'S2'))
    for where in announce, parameter:
        for sent in b'v=0\r\no=x\r\na=fmtp:96 352\r\n', b'a\nb\n', b'a\rb\rc\n', b'\r\n', b'a\r\n\r\nb\n':
            assert body(program, *where, sent) == body(stock, *where, sent) and not body(program, *where, sent)[1]
        assert body(program, *where, b'a\r\nb\r') == ([b'a', b'b'], [])
        assert body(program, *where, b'\r') == ([b''], [])
    def line(image, sent):
        """How much of a request's first line and its end is read, or None to wait for more."""
        u, reg, run = airplay_machine(image, {})
        u.mem_write(text, sent + b'\nafter\n')
        past = []
        u.hook_add(UC_HOOK_MEM_READ, lambda *a: past.append(a[2]), None, text+len(sent), text+len(sent)+16)
        reg('S1', text), reg('S2', len(sent)), reg('S3', 1)
        stop = run(0x406600, 0x406538, 0x40653c, 0x406648, 0x406724)
        assert not past, (sent, past)
        if stop >= 0x406600:
            assert reg('A0') == reg('S5')-1
            return reg('S5') - text
    for sent in b'OPTIONS * RTSP/1.0\r\n', b'CSeq: 1\nmore', b'a\rb', b'\r\n', b'OPTIONS':
        assert line(program, sent) == line(stock, sent), sent
    header = b'OPTIONS * RTSP/1.0\r\n'
    assert line(program, header) == len(header)
    for n in range(len(header)):
        assert line(program, header[:n]) is None
    assert line(program, b'\r') is None
    def length(image, n, room=True):
        """Where a request with a body of n bytes goes, the memory asked for, and the buffer it then has."""
        asked = []
        def realloc(p, size, *_):
            asked.append(size)
            return room and p+16
        _, reg, run = airplay_machine(image, {-0x7e04: realloc, 0x407af8: lambda *_: 0})
        reg('S1', text), reg('S7', n)
        return run(0x4066d8, 0x4068dc, 0x4065ac, 0x406600), asked, reg('S1')
    for n in -1, 0, 512, 513, 3 << 20, (8 << 20)-1:
        assert length(program, n) == length(stock, n), n
    assert length(program, (8 << 20)-1) == (0x4068dc, [(8 << 20)-1], text+16)
    assert length(program, 513, False) == length(stock, 513, False) == (0x4065ac, [513], 0)
    for n in 8 << 20, 90000000, 0x7fffffff:
        assert length(program, n) == (0x4065ac, [], text)
    def challenge(n):
        u, reg, run = airplay_machine(program, {})
        word(u, STACK-0x1000+0x560, n & 0xffffffff)
        reg('S5', text)
        return run(0x405980, 0x4059cc, 0x4064fc) == 0x4059cc and reg('A2')
    assert [challenge(n) for n in (0, 1, 16, 17, -1)] == [0, 1, 16, False, False]

def dac_filter(module):
    """Run V1.39's relocated dac_set_filter with I²C transfers and msleep recorded."""
    import struct
    from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_A0, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0

    text, bss, rodata, sleep = 0x10000, 0x20000, 0x30000, 0x40000
    u = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32)
    u.mem_map(text, 0x50000)
    u.mem_write(text, module[0x70:0x70+0x1e80])
    u.mem_write(rodata, module[0x2890:0x3090])
    assert u.mem_read(text+0x1b5c, 4) == struct.pack('<I', 0x2c820005)
    # Page-aligned bases leave the low half of each relocation intact.
    for i, (sym, base) in enumerate(((18, bss), (194, sleep), (10, rodata), (3, text))):
        hi, a, lo, b = struct.unpack_from('<4I', module, 0x6294+16*i)
        assert (a, lo, b) == (sym*256+5, hi+4, sym*256+6) and 0x12ec <= hi < 0x1400
        u.mem_write(text+hi, struct.pack('<H', base >> 16))
    assert not any(module[0x62d4:0x633c])
    # The last PCM close releases the AIC clocks. Run cs43131_shutdown
    # with the DAC already off (idle) and still on (a quick reopen).
    shutdown = text+0x1e80+0x38
    assert struct.unpack_from('<4I', module, 0x6a3c) == (0x38, 0x1205, 0x40, 0x1206)
    assert not any(module[0x6a4c:0x6a6c])
    u.mem_write(shutdown, module[0x1f28:0x1f48])
    u.mem_write(shutdown, struct.pack('<H', bss >> 16))
    for power in (0, 1, 2):
        u.mem_write(bss+0x60, bytes([1, 1, power, 1]))
        u.reg_write(UC_MIPS_REG_RA, 0x50000)
        u.emu_start(shutdown, 0x50000, count=16)
        assert u.mem_read(bss+0x60, 4) == bytes([1, 0, power, 1])
    writes = []
    def call(cpu, address, size, ctx):
        chip, reg, value = (cpu.reg_read(UC_MIPS_REG_A0+i) for i in range(3))
        writes.append(chip if address == sleep else (chip, reg, value))
        cpu.reg_write(UC_MIPS_REG_V0, int(len(writes) != failed))
    for address in (text+0x2e8, sleep):
        u.mem_write(address, struct.pack('<II', 0x03e00008, 0))  # jr ra; nop
        u.hook_add(UC_HOOK_CODE, call, begin=address, end=address)
    def run(old, new, power=2, clock=1, fail=0):
        nonlocal failed
        failed = fail
        writes.clear()
        u.mem_write(bss+0x56, bytes([old]))
        u.mem_write(bss+0x61, bytes([clock, power]))
        u.reg_write(UC_MIPS_REG_A0, new)
        u.reg_write(UC_MIPS_REG_RA, 0x50000)
        u.reg_write(UC_MIPS_REG_SP, 0x5fff0)
        u.emu_start(text+0x12ec, 0x50000, count=1000)
        assert u.reg_read(UC_MIPS_REG_SP) == 0x5fff0
        return u.mem_read(bss+0x56, 1)[0]
    def chips(reg, val):
        return [(i, reg, val) for i in (0x31, 0x32, 0x30, 0x33)]
    failed = 0
    mute, release = chips(0x90003, 0xa3), chips(0x90003, 0xa0)
    filters = (0x42, 0xc2, 0x02, 0x82, 0x22)
    for old in range(5):
        for new, val in enumerate(filters):
            change = chips(0x90000, val)
            assert run(old, new) == new
            assert writes == (mute + [150] + change + release if 4 in (old, new) else change)
    for new, val in enumerate(filters):
        switch = mute + [150] + chips(0x90000, val) + release
        for i in range(1, 14):
            if i == 5: continue  # msleep
            saved = run(2 if new == 4 else 4, new, fail=i)
            assert writes == (mute + release if i <= 4 else switch)
            # DAC init passes the saved byte back. Retry the requested filter
            # under mute, even when leaving NOS failed on just one chip.
            assert run(saved, saved) == new and writes == switch
            assert run(saved, 2) == 2 and writes == mute + [150] + chips(0x90000, 2) + release
    assert run(0, 4, power=1) == 4 and not writes
    # A filter picked with the PCM closed waits for the next hw_params.
    for power in (0, 1, 2):
        assert run(4, 1, power=power, clock=0) == 1 and not writes
        assert u.mem_read(bss+0x62, 1)[0] == min(power, 1)
    assert run(1, 255) == 0 and writes == chips(0x90000, 0x42)

def airplay_frames(stock, program):
    """alac_decode_frame, run: a packet's own number of samples never goes past the frame, and good packets decode as stock's."""
    import struct
    from mips import HEAP, helpers
    size, room = 352, 64
    def decode(image, packet):
        """The frame, what its size is given as, and whether anything around the decoder's buffers was written."""
        blocks = []
        def malloc(n, *_):
            blocks.append(((blocks[-1][0]+blocks[-1][1]+2*room+7)//8*8 if blocks else HEAP+room, n))
            return blocks[-1][0]
        def calloc(n, each, *_):
            u.mem_write(malloc(n*each), bytes(n*each))
            return blocks[-1][0]
        u, _, _ = airplay_machine(image, {-0x7c44: malloc, -0x7c1c: calloc})
        w, r, _, _, _, call = helpers(u)
        u.mem_write(HEAP, b'\xa5'*0x10000)
        alac = call(0x40c114, 16, 2)
        w(alac+0x2c, size), u.mem_write(alac+0x31, b'\x10')  # as player_play sets them
        call(0x40ae38, alac)
        out, sent, length = malloc(4*size), malloc(len(packet)+8), malloc(4)
        u.mem_write(sent, packet.ljust(len(packet)+8, b'\0'))
        call(0x40af7c, alac, sent, out, length)
        clean = all(bytes(u.mem_read(at, room)) == b'\xa5'*room for p, n in blocks for at in (p-room, p+n))
        return bytes(u.mem_read(out, 4*size)), r(length), clean
    def packet(channels, count=None, sent=size):
        """An uncompressed packet of a sound that climbs, with its own number of samples or without."""
        bits = f'{channels-1:03b}' + '0'*16 + ('0' if count is None else '1') + '001' + ('' if count is None else f'{count:032b}')
        bits += ''.join(f'{(i*7+c*1000) & 0xffff:016b}' for i in range(sent) for c in range(channels))
        return int(bits.ljust(-len(bits) % 8 + len(bits), '0'), 2).to_bytes((len(bits)+7)//8, 'big')
    for channels in 1, 2:
        full = b''.join(struct.pack('<2h', i*7, i*7+1000 if channels == 2 else 0) for i in range(size))
        # Stock writes mono into the left channel only. The reused right channel must go quiet too.
        original = full if channels == 2 else b''.join(struct.pack('<h', i*7) + b'\xa5\xa5' for i in range(size))
        for count in None, size:
            assert decode(stock, packet(channels, count)) == (original, 4*size, True)
            assert decode(program, packet(channels, count)) == (full, 4*size, True)
        for count in 0, 1, 100, size-1:
            assert decode(program, packet(channels, count, count)) == (full[:4*count].ljust(4*size, b'\0'), 4*size, True)
        for count in size+1, 2*size, 4096:
            assert decode(program, packet(channels, count, count)) == (bytes(4*size), 4*size, True), count

def dac_loader(stock, installed):
    """Run S11's codec script with insmod reporting the module and its arguments."""
    import pathlib, subprocess, tempfile
    from build import DAC_CODEC, DAC_HOOK, DAC_NO_BOOST
    assert installed == stock.replace(*DAC_HOOK)
    script = installed.replace(b'/mnt/data/config.ini', b'config.ini').replace(b'insmod ', b'echo insmod ')
    with tempfile.TemporaryDirectory() as tmp:
        config = pathlib.Path(tmp)/'config.ini'
        def load(): return subprocess.check_output(['sh', '-c', script], cwd=tmp)
        assert load() == stock  # first boot or reset
        for settings in ('[PLAYSET]\nGAIN=0\n', '[Q2POD]\nDACBOOST=1\n', '[Q2POD]\nDACBOOST=bad\n',
                         '[Q2POD]\n[SYSSET]\nDACBOOST=0\n'):
            config.write_text(settings)
            assert load() == stock
        config.write_text('[Q2POD]\nDACBOOST=0\n[SYSSET]\n')
        assert load() == stock.replace(pathlib.Path(DAC_CODEC).name.encode(), pathlib.Path(DAC_NO_BOOST).name.encode())

dac_line = b'insmod codec_cs43131.ko a=1 b=2\n'  # stock's own script, in the ZIP, is asked below
dac_loader(dac_line, dac_line.replace(*DAC_HOOK))

def airplay_setup(stock, program):
    """ANNOUNCE's format and SETUP, run: a session the receiver can't play is answered 400, any other set up as by stock."""
    from mips import HEAP, STACK, helpers, word
    conn, request, answer, text = (HEAP+0x1000*i for i in range(4))
    def machine(image, more):
        def cstr(p):
            return bytes(u.mem_read(p, 256)).split(b'\0')[0]
        def strstr(p, part, *_):
            at = cstr(p).find(cstr(part))
            return p+at if at >= 0 else 0
        def strtol(p, end, base, _):
            import re
            assert p and (end, base) == (0, 10)
            return int((re.match(rb' *-?\d+', cstr(p)) or [b'0'])[0])
        def strsep(place, *_):
            p = int.from_bytes(u.mem_read(place, 4), 'little')
            if p:
                n = len(cstr(p).split(b' ')[0])
                word(u, place, p+n+1 if u.mem_read(p+n, 1) == b' ' else 0)
                u.mem_write(p+n, b'\0')
            return p
        u, reg, run = airplay_machine(image, {
            -0x7d20: lambda a, b, *_: cstr(a).lower() != cstr(b).lower(), -0x7be8: strstr, -0x7cf0: strtol, -0x7ba0: strsep,
            -0x7cac: lambda p, c, *_: p+cstr(p).index(bytes([c])), -0x7d84: lambda *_: 0, -0x7d6c: lambda *_: 7, -0x7d80: lambda *_: 0,
            -0x7cc0: lambda *_: 0, 0x404ae4: lambda *_: 0, 0x407b90: lambda *_: 0, **more})  # 0x404ae4 takes the player
        return u, reg, run
    def setup(image, bits, rate, transport):
        """The answer's code and the ports the session is given."""
        calls = []
        u, _, _ = machine(image, {0x40857c: lambda *a: calls.append(a[1:]) or 6000, 0x40a008: lambda *a: calls.append(a[0]) or 0, 0x4049bc: lambda *_: 0})
        w, r, _, _, _, call = helpers(u)
        w(conn+0x28, 352, 0, bits), w(conn+0x50, rate)
        w(answer+0x9c, 400)  # the request loop sets this before dispatch at 0x4058ec
        w(request, 2, text, text+16), w(request+0x44, text+32, text+48)
        for at, value in (0, b'CSeq'), (16, b'Transport'), (32, b'3'), (48, transport):
            u.mem_write(text+at, value + b'\0')
        call(0x404b94, conn, request, answer)
        return r(answer+0x9c), calls
    usual = b'RTP/AVP/UDP;unicast;interleaved=0-1;mode=record;control_port=6001;timing_port=6002'
    for transport in usual, b'RTP/AVP/UDP;timing_port=6002;control_port=6001', b'RTP/AVP/UDP;unicast', b'control_port=6001':
        assert setup(program, 16, 44100, transport) == setup(stock, 16, 44100, transport)
    good = setup(program, 16, 44100, usual)
    assert good[0] == 200 and good[1][0][:2] == (6001, 6002) and good[1][1:] == [conn+4]
    for bits, rate in (0, 0), (24, 44100), (16, 48000), (16, 0), (0, 44100):
        assert setup(program, bits, rate, usual) == (400, [])
    def numbers(image, line):
        u, reg, run = machine(image, {})
        u.mem_write(text, line + b'\0'), word(u, conn, text)
        reg('S1', conn), reg('S0', answer), reg('S2', answer+48)
        whole = run(0x4048ac, 0x4048f0, 0x40493c) == 0x4048f0
        return whole and [int.from_bytes(u.mem_read(answer+4*i, 4), 'little') for i in range(12)]
    line = b'96 352 0 16 40 10 14 2 255 0 0 44100'
    assert numbers(program, line) == numbers(stock, line) == [int(n) for n in line.split()]
    assert numbers(program, line + b' 7') == numbers(stock, line + b' 7')
    for short in b'', b'96', b'96 352 0 16', line[:-6]:
        assert not numbers(program, short), short
    ended = []
    u, _, _ = machine(program, {0x407a20: lambda *_: ended.append(1) or 0})
    w, r, _, _, _, call = helpers(u)
    w(0x42a89c, 1)  # a stream is open, and stays so
    assert call(0x40857c, conn, 6001, 6002) == 0 and r(0x42a89c) == 1 and not ended

def bt_call_registers():
    """Registers a bluetoothd call stub can overwrite after returning a word in v0."""
    from unicorn import mips_const
    return [getattr(mips_const, 'UC_MIPS_REG_' + n) for n in 'V1 A0 A1 A2 A3 T0 T1 T2 T3 T4 T5 T6 T7 T8 T9 GP'.split()]

def check_link_loss(stock, daemon):
    """connection_lost and auto_config, run with everything they call recorded: the order, and no call once the session is gone."""
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_T9, UC_MIPS_REG_V0
    from mips import player, helpers
    used = bt_call_registers()
    import itertools
    session, setup, sep, stream, error = (0x3000000 + i * 1024 for i in range(5))
    def machine(image, start, end, answer=session):
        u = player(image)
        w, r, arg, _, _, call = helpers(u)
        w(0x137630, 0x2800000), w(0x1379d0, 0x2800004)  # g_slist_foreach, g_free
        calls = []
        def stub(u, pc, size, _):
            if start <= pc < end or pc == 0x2000000: return
            own = u.reg_read(UC_MIPS_REG_T9) == pc  # position-independent code finds its data by it
            calls.append((pc if own else -pc, arg(0), arg(1), arg(2)))
            u.reg_write(UC_MIPS_REG_V0, answer)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            for reg in used: u.reg_write(reg, 0x5a5a5a5a)
        u.hook_add(UC_HOOK_CODE, stub)
        return w, r, call, calls
    def lost(image):
        w, r, call, calls = machine(image, 0x206a8, 0x207bc)
        w(session + 0x20, stream)
        call(0x206a8, session, 104)
        assert r(session + 0x20) == 0
        return calls
    was, now = lost(stock), lost(daemon)
    streams, told = (0x2800000, stream, 0x22d10, session), (0x2036c, session, 104)
    at = was.index(streams)
    assert was[at + 1][:3] == told and now[at][:3] == told and now[at + 1] == streams
    assert now[:at] == was[:at] and now[at + 2:] == was[at + 2:]
    def answered(image, *fields):
        link, err, done, kind, has_stream, answer = fields
        w, r, call, calls = machine(image, 0x1ac5c, 0x1adb8, answer)
        w(setup, 0, link, 0, sep, 0, stream, err, done)
        w(sep + 8, kind), w(sep + 0x14, has_stream)
        return call(0x1ac5c, setup), r(setup + 0x18), calls[:]
    for rest in itertools.product((0, error), (0, 0x2800008), (0, 1), (0, stream), (0, session)):
        assert answered(daemon, session, *rest) == answered(stock, session, *rest), rest
        assert answered(daemon, 0, *rest) == (0, rest[0], []), rest

def check_reply_sizes(stock, daemon):
    """sdp_extract_attr and read_by_type_cb accept the same good answers as stock and refuse impossible sizes."""
    import struct
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_V0
    from mips import player, helpers
    used = bt_call_registers()
    answer, scratch, operation, slots = 0x3000000, 0x3001000, 0x3001400, (0x1378bc, 0x1377cc, 0x137974)  # calloc, free, syslog
    def machine(image, stub):
        u = player(image)
        w, r, arg, _, _, call = helpers(u)
        for i, slot in enumerate(slots): w(slot, 0x2800000 + 4 * i)
        def code(u, pc, size, _):
            result = stub(pc, arg)
            if result is None: return
            u.reg_write(UC_MIPS_REG_V0, result)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            for reg in used: u.reg_write(reg, 0x5a5a5a5a)
        u.hook_add(UC_HOOK_CODE, code)
        return u, r, call
    def sdp(image, body):
        """What an answer reads as, (type, value) with a list's elements for its value, and the bytes it took."""
        heap = [0x3100000]
        def stub(pc, arg):
            if pc == 0x2800000:
                heap[0] += 64
                return heap[0]
            return 0 if 0x2800000 < pc <= 0x2800008 else None
        u, r, call = machine(image, stub)
        u.mem_write(answer, body)
        def tree(d):
            out = []
            while d:
                kind = r(d) & 255
                out.append((kind, tree(r(d + 8)) if 0x35 <= kind <= 0x3f else bytes(u.mem_read(d + 8, 2))))
                d = r(d + 0x20)
            return out
        return tree(call(0xb63f0, answer, len(body), scratch, 0)), r(scratch)
    number, u16 = b'\x08\x2a', b'\x09\x01\x02'
    whole = [number, b'\x35\x00', b'\x35\x02' + number, b'\x36\x00\x05' + u16 + number, b'\x37\x00\x00\x00\x03' + u16,
             b'\x35\x0c\x35\x03' + u16 + b'\x35\x05' + number + u16, b'\x35\x04\x3d\x02' + number]
    for body in whole: assert sdp(daemon, body) == sdp(stock, body), body.hex()
    assert sdp(daemon, whole[5])[0] == [(0x35, [(0x35, [(9, b'\2\1')]), (0x35, [(8, b'\x2a\0'), (9, b'\2\1')])])]
    def list_size(image, size):
        u, r, call = machine(image, lambda pc, arg: None)
        u.mem_write(answer, b'\x37' + struct.pack('>I', size))
        return call(0xb3114, answer, 5, scratch, scratch + 4), struct.unpack('<i', struct.pack('<I', r(scratch + 4)))[0]
    for size in (0, 1, 255, 256, 0x7fff, 0x8000, 0xffff): assert list_size(daemon, size) == list_size(stock, size) == (5, size)
    for size in (0x10000, 0x10003, 0x7fffffff, 0x80000000, 0xfffffff9, 0xffffffff): assert list_size(daemon, size) == (0, 0)
    def gatt(image, size, length):
        """What read_by_type_cb hands on of an answer of length bytes, entries of size: (function, its arguments)."""
        calls = []
        def stub(pc, arg):
            if 0xe9504 <= pc <= 0xe9518 and image[pc:pc + 4] == struct.pack('<I', 0x00d3001b):
                assert size >= 2  # divu executes even in the delay slot of a taken branch
            if pc not in (0xe7e60, 0xe8e38): return None
            calls.append((pc, *(arg(i) for i in range(4 if pc == 0xe7e60 else 3))))
            return 0
        u, _, call = machine(image, stub)
        u.mem_write(answer, bytes([size]) + bytes(range(length - 1)))
        call(0xe9464, 9, answer, length, operation)
        return calls
    refused = [(0xe8e38, operation, 0, 0)]
    for size, length in ((2, 3), (4, 5), (4, 9), (7, 15), (7, 14), (21, 22), (255, 256)): assert gatt(daemon, size, length) == gatt(stock, size, length), (size, length)
    assert gatt(daemon, 7, 15) == [(0xe7e60, 9, answer + 1, 14, 7)] + refused
    for size in (0, 1): assert gatt(daemon, size, 2) == gatt(daemon, size, 9) == refused, size

def check_codec_record(stock, daemon):
    """store_remote_sep, run: a headphone's codec record of any length stays inside its text's 256 bytes."""
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0
    from mips import player, helpers
    used = bt_call_registers()
    def record(image):
        u = player(image)
        w, r, arg, _, cstr, call = helpers(u)
        w(0x1379c0, 0x2800000), w(0x1378b4, 0x2800004)  # sprintf, g_key_file_set_string
        service, stored, text = 0x3000000, [], []
        def stub(u, pc, size, _):
            result = {0x21510: service, 0x21500: 5, 0x21508: 1, 0x21518: 1}.get(pc)  # its codec, seid, type, delay reporting
            if pc == 0x2800000:
                values = [arg(2), arg(3), r(u.reg_read(UC_MIPS_REG_SP) + 16)]
                form = cstr(arg(1)).decode().replace('hh', '')
                out = form % tuple(v & 255 for v in values[:form.count('%')])
                text.append((arg(0), len(out)))
                u.mem_write(arg(0), out.encode() + b'\0')
                result = len(out)
            elif pc == 0x2800004:
                stored.append((cstr(arg(2)), cstr(arg(3))))
                result = 0
            if result is not None:
                u.reg_write(UC_MIPS_REG_V0, result)
                u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
                for reg in used: u.reg_write(reg, 0x5a5a5a5a)
        u.hook_add(UC_HOOK_CODE, stub)
        def run(length):
            stored.clear(), text.clear()
            u.mem_write(service, bytes([7, length, 0]) + bytes(range(253)))
            call(0x16d54, 0x3000400, 0x3000800)
            return stored[0], max(at + n + 1 for at, n in text[1:]) - text[1][0]  # after the endpoint's number, its value piece by piece
        return run
    was, now = record(stock), record(daemon)
    for length in range(2, 126):
        assert now(length) == was(length) and now(length)[1] <= 256, length
    assert now(125)[0][1] == b'01:00:01:' + bytes(range(1, 124)).hex().encode()
    for length in (0, 1, 126, 150, 255):  # what loading refuses, and no byte more
        assert now(length) == ((b'05', b'01:00:01:'), 10), length

def airplay_queries(stock, program):
    """The receiver answers complete questions as stock does, using only the bytes received this time."""
    import struct
    from unicorn import UC_HOOK_MEM_READ
    from mips import HEAP, STACK, word
    packet = HEAP+0x2000
    def answered(image, sent, previous=b''):
        """The bytes past a short datagram can still hold the previous question."""
        def strncmp(a, b, n, *_):
            assert packet <= a and a+n <= packet+len(sent)
            return bytes(u.mem_read(a, n)).split(b'\0')[0] != bytes(u.mem_read(b, n)).split(b'\0')[0]
        u, reg, run = airplay_machine(image, {-0x7d18: strncmp, 0x407b90: lambda *_: 0})
        u.mem_write(packet, previous.ljust(0x600, b'\0'))
        u.mem_write(packet, sent)
        name, server, sp = HEAP+0x100, HEAP+0x200, STACK-0x1000
        u.mem_write(name, b'0123456789AB@Q2\0')
        word(u, server+0xc, packet), word(u, server+0x20, name)
        for slot in 0xb0, 0xb8, 0xc0, 0xc4:  # the pages of its texts
            word(u, sp+slot, 0x410000)
        reg('S0', server), reg('S7', sp+0x20), reg('V0', len(sent))
        def check_read(u, access, address, size, *_):
            assert packet <= address and address+size <= packet+len(sent), (address-packet, size, len(sent))
        u.hook_add(UC_HOOK_MEM_READ, check_read, None, HEAP+0x1000, HEAP+0x100000)
        return run(0x40e298, 0x40e104, 0x40e108, 0x40e3d8) == 0x40e3d8
    def query(*names, flags=0, count=None):
        ask = b''.join(b''.join(bytes([len(p)]) + p for p in n.split(b'.')) + b'\0' + struct.pack('>2H', 12, 1) for n in names)
        return struct.pack('>6H', 0, flags, len(names) if count is None else count, 0, 0, 0) + ask
    raop, other, mine = b'_raop._tcp.local', b'_services._dns-sd._udp.local', b'0123456789AB@Q2._raop._tcp.local'
    packets = [query(raop), query(other), query(mine), query(other, raop), query(other, mine), query(b'printer.local', other), query(),
               query(raop, flags=0x8400), query(b'someone else\'s Mac._raop._tcp.local'), query(*[other]*40), query(*[other]*40, raop),
               query(other) + b'\xc0\x0c' + struct.pack('>2H', 12, 1)]
    for sent in packets:
        assert answered(program, sent) == answered(stock, sent), sent
    assert [answered(program, sent) for sent in packets[:4]] == [True, False, True, True]
    pointer = b'\xc0\x0c' + struct.pack('>2H', 12, 1)
    for sent in query(raop), query(other, mine), query(other, count=2) + b'\x05_raop' + pointer:
        assert answered(program, sent)
        for n in range(len(sent)):
            assert not answered(program, sent[:n], sent), n
    assert answered(program, query(other, count=3) + pointer + query(raop)[12:])
    for sent in (query(count=0xffff), query(other, count=0xffff), *(query(count=0xffff) + bytes([n])*0x5f4 for n in (1, 0x3f, 0x7f, 0x80, 0xbf, 0xff))):
        assert not answered(program, sent)

def check_avrcp(daemon):
    """The packaged handlers with one live player and a receiver."""
    import struct
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0
    from mips import player, helpers
    u = player(daemon)
    w, r, arg, _, _, call = helpers(u)
    session, target, pdu, link, channel = (0x3000000 + i * 1024 for i in range(5))
    w(session + 4, link, 0, target)
    w(target, target + 64)
    w(link + 0x24, channel)
    w(channel + 16, 672 << 16)
    w(session + 0x2c, 32)
    timers, sent, freed = {}, [], []
    w(0x1379d0, 0x2800000)  # g_free
    w(0x13764c, 0x2800004)  # strcasecmp in the stock status event
    w(r(target) + 4, target + 128)
    w(target + 128, session, 0)  # player's list of sessions

    def stub(u, pc, size, _):
        sp = u.reg_read(UC_MIPS_REG_SP)
        result = 0
        if pc == r(0x137570):  # g_list_prepend
            result = arg(1)
        elif pc == 0x36f38:  # control formatter
            assert arg(0) == r(target) and arg(1) in (1, 2)
            field = bytes.fromhex('00000001006a000158' if arg(1) == 1 else '00000002006a0000')
            u.mem_write(arg(2), field)
            u.mem_write(arg(3), struct.pack('<H', len(field)))
        elif pc == 0x37324:  # GetPlayStatus
            u.mem_write(arg(1) + 7, struct.pack('>IIB', 200000, now, status))
            result = 12
        elif pc == r(0x13749c):
            assert not timers and arg(2) == session
            timers[arg(0)] = arg(1)
            result = 9
        elif pc == r(0x137604):
            assert timers and arg(0) == 9
            timers.clear()
        elif pc == 0x2800000:
            assert not timers
            freed.append(arg(0))
        elif pc == 0x2800004:
            result = 0
        elif pc == 0x351f0:
            sent.append((arg(1), bytes(u.mem_read(r(sp + 16), 12))))
            if failing:
                result = 0xffffffff
        else:
            return
        u.reg_write(UC_MIPS_REG_V0, result)
        u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))

    u.hook_add(UC_HOOK_CODE, stub)
    u.mem_write(pdu, bytes.fromhex('73001003' + '00'*10 + '0100000001'))
    call(0x3bf74, session, pdu, 1, 19)
    assert bytes(u.mem_read(pdu, 14)) == bytes.fromhex('73000b040100000001006a000158')
    u.mem_write(pdu, bytes.fromhex('73001003' + '00'*10 + '0100000002'))
    call(0x3bf74, session, pdu, 1, 19)
    assert bytes(u.mem_read(pdu, 13)) == bytes.fromhex('73000a040100000002006a0000')
    def subscribe(seconds):
        u.mem_write(pdu, bytes.fromhex('0019583100000505') + struct.pack('>I', seconds))
        assert call(r(0x12f6dc), session, pdu, 7) == 15

    def event(number):
        call(0x3e7d8, r(target), number, pdu)  # stock dispatch through the patched event loop

    event(2)  # no subscription, no position read or timer
    assert not timers and not sent
    now, status, failing = 4000, 1, False
    subscribe(4294967)
    assert 4294967000 in timers
    subscribe(1)  # replace the old deadline
    assert 1000 in timers
    now = 84000
    event(1)
    event(2)
    assert call(timers.pop(50), session) == 0 and not timers
    assert sent == [(7, bytes.fromhex('0019583100000505') + struct.pack('>I', now))]
    event(3)
    assert not timers  # a successful reply consumed the request

    status = 2  # paused
    subscribe(1)
    assert not timers
    now = 20000
    event(1)
    assert call(timers.pop(50), session) == 0 and not timers
    assert sent[-1][1][8:] == struct.pack('>I', now)

    # On send failure wait for a player event.
    status, failing = 1, True
    subscribe(1)
    now += 1000
    assert call(timers.pop(1000), session) == 0 and not timers
    failing = False
    event(1)
    assert call(timers.pop(50), session) == 0 and not timers
    assert sent[-1] == (7, bytes.fromhex('0019583100000505') + struct.pack('>I', now))

    subscribe(1)
    w(r(target) + 0x24, 1)  # player reset rejects the existing label
    event(5)
    assert not timers
    w(r(target) + 0x24, 0)
    subscribe(1)
    event(2)
    assert 50 in timers
    call(0x140000, session)
    assert freed == [session] and not timers


def check_replies(stock, daemon):
    """The handlers of another player's messages, run: a whole message is handled as stock does it, any other no further than its own bytes."""
    import struct
    from unicorn import UC_HOOK_CODE
    from unicorn.mips_const import UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_T9, UC_MIPS_REG_V0
    from mips import player, helpers
    used = bt_call_registers()
    import itertools
    from mips import STACK
    session, target, edge = 0x3000000, 0x3000400, 0x7001000  # a message ends where the memory does, so a read past it stops the run
    def machine(image, *own):
        """The image with all but the functions at own recorded: what each call was given, its text or its message."""
        u = player(image)
        w, r, arg, _, cstr, call = helpers(u)
        w(0x1376e8, 0x2800000)  # memcpy
        w(session + 4, target, 0, target, target), w(target, target + 0x40), w(target + 0x78, target + 0x80), w(target + 0xa8, 0x2800004)  # and a player whose volume can be set
        u.mem_map(edge - 0x1000, 0x1000)
        calls, start = [], [0]
        def put(body):
            start[0] = edge - len(body)
            u.mem_write(start[0], body)
            calls.clear()
            return start[0]
        def stub(u, pc, size, _):
            if pc == 0x2000000 or any(a <= pc < b for a, b in own): return
            sp = u.reg_read(UC_MIPS_REG_SP)
            if pc == 0x2800000: u.mem_write(arg(0), bytes(u.mem_read(arg(1), arg(2))))
            elif pc == 0x3525c: calls.append((bytes(u.mem_read(arg(3), r(sp + 16))), r(sp + 20)))  # a request, and what is to read its answer
            elif pc == 0x34fa0: calls.append((bytes(u.mem_read(arg(1), arg(2))), arg(3)))  # one on the browsing channel
            elif pc == 0x429c4: calls.append((cstr(arg(2)), arg(3) - start[0], r(sp + 16)))  # a song's text: what, where, how long
            else: calls.append(pc if u.reg_read(UC_MIPS_REG_T9) == pc else -pc)
            result = target
            if pc == 0xeb8f0:  # g_string_new_len
                result = target + 0x100
                w(result, result + 0x10, arg(1)), u.mem_write(result + 0x10, bytes(u.mem_read(arg(0), arg(1))) + bytes(1))
            elif pc == 0xeb7f0: result = 0  # strstr
            u.reg_write(UC_MIPS_REG_V0, result)
            u.reg_write(UC_MIPS_REG_PC, u.reg_read(UC_MIPS_REG_RA))
            for reg in used: u.reg_write(reg, 0x5a5a5a5a)
        u.hook_add(UC_HOOK_CODE, stub)
        def told(handler, code, body, label=5):
            """A message on the control channel: what its handler called, and the session after it."""
            u.mem_write(session + 0x2e, struct.pack('<H', 0x2a5) + bytes([0]) + bytes(range(1, 15)) + bytes(32))
            w(STACK + 16, put(body), len(body), session)
            for reg in used: u.reg_write(reg, 0x5a5a5a5a)
            call(handler, target, code, 9, label)
            return calls[:], bytes(u.mem_read(session, 0x60))
        return call, calls, put, told, w
    was, now = (machine(image, (0x39a88, 0x39bb4), (0x3e1f0, 0x3e7d8), (0x36b0c, 0x36b84)) for image in (stock, daemon))
    # the settings a player has, asked for by number: no more than there is room for
    settings = lambda *ids: bytes.fromhex('0019581100') + struct.pack('>HB', 1 + len(ids), len(ids)) + bytes(ids)
    for ids in ((), (1,), (2, 3), (1, 2, 3, 4), (0, 9, 3)): assert now[3](0x39a88, 12, settings(*ids)) == was[3](0x39a88, 12, settings(*ids)), ids
    for ids in ((1, 2, 3, 4, 1), (4,) * 255): assert now[3](0x39a88, 12, settings(*ids)) == was[3](0x39a88, 12, settings(*ids[:4])), ids
    # an event it tells of (15, 13), or refuses (10); a new song is asked for, with or without a browsing channel
    readers = {0x3b90c: 0x140f00, 0x3ba14: 0x140d00}
    for browsing, event in itertools.product((0, target), range(256)):
        was[4](session + 0x24, browsing), now[4](session + 0x24, browsing)
        body = bytes.fromhex('001958310000') + bytes([5, event]) + struct.pack('>I', 4000) + bytes(8)
        for code in (15, 13, 10):
            got = now[3](0x3e1f0, code, body)
            if event < 14 or code == 10:
                calls, after = was[3](0x3e1f0, code, body)
                assert got == ([(c[0], readers.get(c[1], c[1])) if type(c) is tuple else c for c in calls], after), (event, code)
                if (event, code) == (2, 15): assert [c[1] for c in got[0] if type(c) is tuple] == [0x140f00 if browsing else 0x140d00], got
            else: assert got[0] == [] and got[1][0x2e:0x40] == bytes.fromhex('a50200') + bytes(range(1, 15)) + b'\0', (event, code)
    # its song
    own = (0x3b190, 0x3bae8), (0x140d00, 0x141400)
    was, now = machine(stock, *own), machine(daemon, *own)
    def song(of, browsing, body):
        call, calls, put, told, _ = of
        if not browsing: return told(0x140d00 if of is now else 0x3ba14, 12, body)[0]
        call(0x140f00 if of is now else 0x3b90c, target, put(body), len(body), session)
        return calls[:]
    part = lambda i, text, n=None: struct.pack('>IHH', i, 106, len(text) if n is None else n) + text
    whole = part(1, 'Žižek – 歌'.encode()) + part(2, b'artist') + part(3, b'') + part(7, b'200000')
    for browsing in (False, True):
        head = (lambda n, count: struct.pack('>BHBB', 0x73, n + 2, 4, count)) if browsing else (lambda n, count: bytes.fromhex('0019582001') + struct.pack('>HB', n + 1, count))
        body = head(len(whole), 4) + whole
        got = song(now, browsing, body)
        assert got == song(was, browsing, body) and (b'Title', len(head(0, 0)) + 8, 15) in got, got
        cut = song(now, browsing, head(3000, 4) + part(1, b'title') + part(2, b'art', 2000))
        assert (b'Artist', len(head(0, 0)) + 8 + 5 + 8, 3) in cut, cut
        song(now, browsing, head(3000, 255) + part(1, b'title'))
        for n in range(len(body) + 1): song(now, browsing, body[:n])


def validate_assets(directory):
    import functools, json, struct, subprocess
    from build import sha, run, fileoff, symbols, BLUEALSA, GRADIENT_LEAF, WM_PAINT_LEAF, QUEUE_LEAF, HELPER, HELPER_LIKE, BOOT, BOOT_HOOK, REMOTE, REMOTE_HOOK, LOG_HOOK, WHEEL_LOG_HOOK, S90PLAY, S11LOGO, LOGO_HOOK, LOGO_LIGHT, BLUEALSA2, BT_KEEPALIVE, BLUETOOTHD, BT_GRACE, RTC_WRITE, RTC_READ, WIFI_LPS, HOOKS, WATCHDOG, WATCHDOG_SLEEP, DROP_CACHES, STREAM_POLL_CALLS, CARD_UMOUNTS, TIDAL_URL_COPY, DARK_POLLS, WHEEL_TS_READ, PDR
    from ipod import (ART_PLACEHOLDERS, sized_art, AUDIT, TOOLBAR_SWITCHES, BOTTOM, CONFIRM, VOLUME, BIGCOVER, BC_ART, BC_TITLE_PAD, QUICK_SETTINGS, QS_TOP, QS_LABEL_GAP, QS_LABEL_H,
                      QS_LABEL_W, QS_ROW_GAP, QS_PITCH, QS_BAR, QS_TOUCH, QS_EDGE, QS_SUN, HOME_LABEL_END, HOME_LIST_W, HOME_TEXT_X, HOME_TOP, PITCH, ARTIST_PAGE, HOME_OURS, HOME_PAGE, HOME_ROWS, NAVBAR_ONLY, PLAYING_PAGE, SET_ROW, SET_ROWS, SET_TOP, UI_ASSETS,
                      NP_BAR, NP_TOUCH, NP_MARGIN, NP_POS_X, NP_TOP, STATUS_BAR, STATUS_HIDDEN, STATUS_LEFT, STATUS_MARGIN, STATUS_RIGHT, CLOCK_MIN, CLOCK_TEXT, corner_inset, corner_x,
                      STATUS_ICONS, status_icon, QUIET_ICONS, quiet_icon, SET_ICON, SET_STOCK_ICON, SETTINGS_ICONS, SETTINGS_SLIDERS, decode, slider_plain, imagemagick, inc, png_header, settings_icon, walk,
                      patch_asset, patch_code, patch_style, style_props, SLIDE, SET0, STOCK_ROWS, status_metrics, CLASSIC_LIGHT_FONT_SRC, NP_IPOD_TIME_WS)
    manifest = json.loads((directory/'manifest.json').read_text())
    stock = (directory/'stock-demo').read_bytes()
    demo = (directory/'demo').read_bytes()
    payload_symbols = symbols(directory/'patch.elf')
    from build import BASE, SCRATCH, SCRATCH_MAX, ROOTFS_FREE_MIN
    assert manifest['payload_room'] == SCRATCH - BASE - (directory/'patch.bin').stat().st_size
    assert manifest['state_room'] == SCRATCH + SCRATCH_MAX - payload_symbols['__scratch_end']
    assert manifest['rootfs_room'] == (directory/'stock.squashfs').stat().st_size - (directory/'rootfs.squashfs').stat().st_size - ROOTFS_FREE_MIN
    row_guards(directory/'stock-demo', stock, payload_symbols)
    library_queries(stock, demo)
    from build import patch_timezones, TIMEZONES, CJK, english_ui
    zones = bytearray(stock)
    patch_timezones(zones)
    start = fileoff(stock, 0x782f90)
    labels = [zones[start+i*32:start+(i+1)*32].split(b'\0')[0] for i in range(1+len(TIMEZONES))]
    assert labels == [b'timedate_auto'] + [label.encode() for label, _ in TIMEZONES]
    assert demo[start:start+28*64] == zones[start:start+28*64]
    for address in (0x4c1d48, 0x4c2048, 0x4c2564, 0x508998):
        off = fileoff(stock, address)
        assert demo[off:off+4] == zones[off:off+4]
    assert manifest['version'].encode()+b'\0' in demo
    # A widget's style, as stock's widget_update_style passes it to the style's notify: lw $4, W_ASTYLE($16).
    astyle = inc('W_ASTYLE')
    off = fileoff(stock, 0x675788)
    assert int.from_bytes(stock[off:off+4], 'little') == 0x8e040000 | astyle
    # .pdr (build.py PDR), past every LOAD segment, ships zeroed.
    assert demo[PDR[0]:PDR[0]+PDR[1]] == bytes(PDR[1]) and any(stock[PDR[0]:PDR[0]+PDR[1]])
    # The RTC is written in UTC: the one hwclock -w literal gains -u in its own padding.
    assert demo.index(RTC_WRITE[1]) == stock.index(RTC_WRITE[0])
    # and read at boot as UTC: the one hwclock -s literal gains -u the same way.
    assert demo.index(RTC_READ[1]) == stock.index(RTC_READ[0]) and RTC_READ[0] not in demo
    # Wi-Fi keeps its power save: network_checkstatus's lps=0 becomes lps=2, the one byte at file
    # offset 0x389fdd, and networkGetWifiSignal jumps to the payload, which reads rx_signal instead.
    assert demo.index(WIFI_LPS[1]) == stock.index(WIFI_LPS[0]) == 0x389fdd - 25 and WIFI_LPS[0] not in demo
    assert [i for i in range(0x389fb0, 0x38a010) if demo[i] != stock[i]] == [0x389fdd] and demo[0x389fdd:0x389fde] == b'2'
    off = fileoff(stock, HOOKS['networkGetWifiSignal'][0])
    assert demo[off:off+8] == j(payload_symbols['ringnav_wifi_signal']).to_bytes(4, 'little') + bytes(4)
    # The slide hint names a stock animator and gives it a duration (a missing one means stock's 500 ms).
    assert re.fullmatch(r'htranslate\(duration=\d+\)', SLIDE) and b'\0htranslate\0' in stock
    # The animated lookup pages need synchronous unwind.
    for address, slot in ((0x4a8044, 0x468), (0x4af9ac, 0x468), (0x53badc, 0x420)):
        off = fileoff(stock, address)
        want = struct.pack('<III', 0x8f99a91c, 0x0320f809, 0x8fa40000 | slot)
        assert demo[off:off+12] == want
    # Every hook and leaf jumps to its payload function (build.py pins the leaves' words): the
    # leaves are window_manager_paint (card games), style_get_gradient and main_loop_queue_event.
    for address, name in [*(h[:2] for h in HOOKS.values()), WM_PAINT_LEAF[1:3], GRADIENT_LEAF[1:3], QUEUE_LEAF[1:3]]:
        off = fileoff(stock, address)
        assert demo[off:off+8] == j(payload_symbols[name]).to_bytes(4, 'little') + bytes(4)
    from build import AUDIO_EXTENSION_CALLS
    for entry, address in zip(manifest['audio_extension_calls'], AUDIO_EXTENSION_CALLS, strict=True):
        off = fileoff(stock, address)
        assert entry['address'] == hex(address)
        assert struct.unpack_from('<I', stock, off)[0] == int(entry['original'], 16)
        assert struct.unpack_from('<I', demo, off)[0] == int(entry['replacement'], 16)
        assert stock[off-8:off-4] == struct.pack('<I', 0x8f99fa38)
    changed = manifest['changed_assets']
    xx = 'release/assets/default/raw/images/xx/'
    STOCK_NAMED_ICONS = ('menu_coverflow.png', 'menu_coverflowdown.png')
    # Read the packed images independently of the builder. Multiple layout checks revisit
    # the same small UI assets, but there's no need to hold onto the player, libraries or fonts.
    pages = {}
    def read(image, rel):
        key = image, rel
        if key not in pages:
            data = subprocess.check_output(['unsquashfs', '-processors', '1', '-cat', str(directory/image), rel])
            if not rel.endswith('.bin'): return data
            pages[key] = data
        return pages[key]
    # Stock's other executables and libraries ship their .pdr zeroed too (build.py zero_pdr), each otherwise stock's;
    # hciplayer's, patched, too.
    from build import zero_pdr, DAC_CODEC, patch_dac_filter, AIC, patch_aic_clocks, MSC, patch_msc_remove, PTHRES, patch_pthres
    from build import BLUEALSA_APLAY, patch_bt_receive
    for rel in ('release/bin/libawtk.so', 'usr/lib/libasound.so.2.0.0'):
        old = read('stock.squashfs', rel)
        assert read('rootfs.squashfs', rel) == zero_pdr(old, rel) != old, rel
    # The rebuilt third-party components (tools/thirdparty.py, docs/third-party.md): every file it installs is the
    # one the manifest records, in place of stock's.
    import hashlib, thirdparty
    rebuilt = manifest['thirdparty']['files']
    assert set(rebuilt) == {path for entries in thirdparty.INSTALL.values() for path in entries}
    for rel, record in rebuilt.items():
        assert hashlib.sha256(read('rootfs.squashfs', rel)).hexdigest() == record['sha256'] != record['original_sha256'], rel
        assert hashlib.sha256(read('stock.squashfs', rel)).hexdigest() == record['original_sha256'], rel
    player = read('rootfs.squashfs', 'usr/bin/hciplayer')
    assert zero_pdr(player, 'hciplayer') == player
    assert read('rootfs.squashfs', 'etc/q2-pod-license.txt') == (ROOT/'LICENSE').read_bytes()
    for name in ('dse-notice.txt', 'studio-notice.txt', 'spatial-notice.txt'):
        assert read('rootfs.squashfs', 'etc/' + name) == (ROOT/'assets/surround'/name).read_bytes(), name
    # Every stock UI asset with Chinese text is given in English (english_ui), the edited ones after their edit.
    ui = 'release/assets/default/raw/ui/'
    stock_listing = run('unsquashfs', '-l', directory/'stock.squashfs').splitlines()
    chinese = {l.removeprefix('squashfs-root/'+ui) for l in stock_listing
               if l.startswith('squashfs-root/'+ui) and l.endswith('.bin') and l.removeprefix('squashfs-root/') not in STOCK_EQ + STOCK_PAGES}
    chinese = {rel for rel in chinese if CJK.search(read('stock.squashfs', ui+rel).decode('utf-8', 'replace'))}
    assert chinese and {'testmode/test_key.bin', 'kb_default_t9.bin', 'dialog/search_dialog.bin'} <= chinese
    # language.c renames the capitals' first page:lower, which must be their one case key, the arrow (t9_layout), in
    # both keyboards: kb_default_t9.bin has T9_PAGES' pages alone, kb_kana.bin (a Japanese pack's) is its tree and
    # root name with the kana pages after them
    from build import KANA_UI, KEYBOARDS, T9_KANA, T9_PAGES
    from build import DLNA, patch_dlna
    stock_keyboard = read('stock.squashfs', ui+'kb_default_t9.bin')
    for name in KEYBOARDS:
        assert read('rootfs.squashfs', ui+name) == english_ui(name, stock_keyboard), name
    t9, kana = (decode(read('rootfs.squashfs', ui+rel)) for rel in ('kb_default_t9.bin', KANA_UI))
    assert [page[2]['name'] for page in t9[3][1][3]] == list(T9_PAGES)
    assert [page[2]['name'] for page in kana[3][1][3][len(T9_PAGES):]] == list(T9_KANA)
    kana[3][1][3][len(T9_PAGES):] = []
    assert kana == t9
    upper = next(n for n in walk(t9) if n[2].get('name') == 'upper')
    assert [n[2].get('style:normal:bg_image') for n in walk(upper) if n[2].get('name') == 'page:lower'] == ['keyboard_upper']
    patched_ui = set(UI_ASSETS)
    from build import CSTL, patch_deque, SYNCLINK_LIBRARIES
    assert set(changed) == set(SYNCLINK_LIBRARIES) | {ui+p for p in patched_ui | set(STOCK_ROWS) | chinese} | {
        'release/assets/default/raw/styles/'+p for p in AUDIT['styles']} | {
        xx+n for n in SETTINGS_ICONS | QUIET_ICONS | STATUS_ICONS | ART_PLACEHOLDERS} | {'release/assets/default/raw/strings/en_US.bin', FONT, TAG_C, TAGLIB, DAC_CODEC, AIC, MSC, PTHRES, BLUEALSA_APLAY, 'usr/bin/shairport', *WEB} | {
        'usr/share/web/cgi-bin/%s.cgi' % n for n in ('create', 'delete', 'list', 'download', 'upload')} | {
        xx+n for n in STOCK_NAMED_ICONS} | {DLNA, CSTL}
    master = (ROOT/'assets/icons/default_album_home.png').read_bytes()
    for name, size in ART_PLACEHOLDERS.items():
        old, new = read('stock.squashfs', xx+name), read('rootfs.squashfs', xx+name)
        assert png_header(new)[:2] == (size, size), name
        assert new == sized_art(master, size), name
        assert changed[xx+name] == dict(original_sha256=sha(old), sha256=sha(new))
        # transparent corners, not black, over a selected row
        assert imagemagick('png:-', '-format', '%[fx:p{0,0}.a]', 'info:', data=new) == b'0', name
    games = read('rootfs.squashfs', xx+'local_games.png')
    assert games == (ROOT/'assets/icons/local_games.png').read_bytes()
    assert png_header(games) == (52, 52, 8, 6)
    assert imagemagick('png:-', '-format', '%[fx:p{0,0}.a]', 'info:', data=games) == b'0'
    # Library's Apps and App Store rows: the card app's 52 px square disc, stock's System Update icon
    assert read('rootfs.squashfs', xx+'local_apps.png') == (ROOT/'assets/icons/stream_app.png').read_bytes()
    assert read('rootfs.squashfs', xx+'local_store.png') == read('stock.squashfs', xx+'system_update.png')
    # Only Streaming uses the smaller TIDAL logo. Folder still has the stock copy.
    assert read('rootfs.squashfs', xx+'list_tidal.png') == read('stock.squashfs', xx+'list_tidal.png')
    assert png_header(read('rootfs.squashfs', xx+'stream_tidal.png')) == (SET_ICON, SET_ICON, 8, 6)
    # The Store ships the credits. Check the published sheet's fallback and every listed square.
    art = ROOT/'assets/icons'
    assert read('rootfs.squashfs', xx+'store-NOTICE.txt') == (art/'store-NOTICE.txt').read_bytes()
    count = len((art/'store.list').read_bytes().splitlines())  # one per repo, plus the fallback in place of the digest
    visible = imagemagick('png:-', '-crop', '40x40', '-alpha', 'extract', '-format', '%[fx:maxima] ', 'info:', data=(art/'store.png').read_bytes())
    assert visible.split()[:count] == [b'1'] * count
    # Now Playing's heart: the rating fill (ratings.c) cuts play_fav's rows FAV_HEART_TOP for FAV_HEART_ROWS
    heart = imagemagick('png:-', '-format', '%@', 'info:', data=read('rootfs.squashfs', xx+'play_fav.png'))
    rows = {k: int(re.search(rf'#define {k} (\d+)', (ROOT/'patch/ratings.c').read_text())[1]) for k in ('FAV_HEART_TOP', 'FAV_HEART_ROWS')}
    assert re.fullmatch(rb'\d+x(\d+)\+\d+\+(\d+)', heart).groups() == (b'%d' % rows['FAV_HEART_ROWS'], b'%d' % rows['FAV_HEART_TOP']), heart
    flow = read('rootfs.squashfs', xx+'default_album_flow.png')
    assert flow == sized_art(master, 160) and png_header(flow) == (160, 160, 8, 6)
    assert read('rootfs.squashfs', xx+'default_album_home.png') == master
    # Home: Carousel's cards in their own colours, stock's untouched, Coverflow's and the Shortcut's added.
    for name in ICONS:
        assert read('rootfs.squashfs', xx+name) == (ROOT/'assets/icons'/name).read_bytes(), name
    for name in STOCK_NAMED_ICONS:  # stock V1.39's Album Wall card icons have Cover Flow's names: ours take their place
        assert name in ICONS and changed[xx+name] == dict(original_sha256=sha(read('stock.squashfs', xx+name)), sha256=sha((ROOT/'assets/icons'/name).read_bytes()))
    from build import DAC_LOADER, DAC_NO_BOOST
    old, new = read('stock.squashfs', DAC_CODEC), read('rootfs.squashfs', DAC_CODEC)
    assert changed[DAC_CODEC] == dict(original_sha256=sha(old), sha256=sha(new))
    assert new == patch_dac_filter(old) and len(new) == len(old)
    dac_loader(read('stock.squashfs', DAC_LOADER), read('rootfs.squashfs', DAC_LOADER))
    # The default keeps stock's +1dB_EN. Off changes only that bit in the two init tables.
    boosted, quiet = (struct.pack('<2I', 0x80000, v) for v in (0x31, 0x30))
    assert old.count(boosted) == new.count(boosted) == 2
    assert read('rootfs.squashfs', DAC_NO_BOOST) == new.replace(boosted, quiet)
    dac_filter(new)
    old, new = read('stock.squashfs', DLNA), read('rootfs.squashfs', DLNA)  # test/dlna_library.py runs it
    assert changed[DLNA] == dict(original_sha256=sha(old), sha256=sha(new))
    assert new == patch_dlna(old) and len(new) == len(old)
    old, new = read('stock.squashfs', AIC), read('rootfs.squashfs', AIC)
    assert changed[AIC] == dict(original_sha256=sha(old), sha256=sha(new))
    assert new == patch_aic_clocks(old) and len(new) == len(old)
    aic_clocks(new)
    old, new = read('stock.squashfs', MSC), read('rootfs.squashfs', MSC)
    assert changed[MSC] == dict(original_sha256=sha(old), sha256=sha(new))
    assert new == patch_msc_remove(old) and len(new) == len(old)
    msc_remove(new)
    from build import SYNCLINK_LIBRARIES, patch_synclink
    for path, servers in zip(SYNCLINK_LIBRARIES, (((0x1f20, 0x305c, 0x9e, 0x4428, 0x170),), ((0x1b970, 0x1d67c, 0xc6, 0x1de3c, 0x160), (0x185b4, 0x1af94, 0, 0x19518, 0x114)))):
        old, new = read('stock.squashfs', path), read('rootfs.squashfs', path)
        assert changed[path] == dict(original_sha256=sha(old), sha256=sha(new))
        assert new == patch_synclink(old, path) and len(new) == len(old)
        for server in servers: synclink_messages(new, *server)
    from build import SHAIRPORT, patch_airplay_items
    old, new = read('stock.squashfs', SHAIRPORT), read('rootfs.squashfs', SHAIRPORT)
    airplay_requests(old, new)
    assert changed[SHAIRPORT] == dict(original_sha256=sha(old), sha256=sha(new))
    airplay_frames(old, new)
    assert new == zero_pdr(patch_airplay_items(old), SHAIRPORT) and len(new) == len(old)
    airplay_setup(old, new)
    airplay_items(new)
    airplay_queries(old, new)
    old, new = read('stock.squashfs', CSTL), read('rootfs.squashfs', CSTL)
    assert changed[CSTL] == dict(original_sha256=sha(old), sha256=sha(new))
    assert new == zero_pdr(patch_deque(old), CSTL) and len(new) == len(old)
    deque_reads(old)
    deque_reads(new)
    old, new = read('stock.squashfs', PTHRES), read('rootfs.squashfs', PTHRES)
    assert changed[PTHRES] == dict(original_sha256=sha(old), sha256=sha(new))
    assert new == patch_pthres(old) and len(new) == len(old)
    pressure_filter(new)
    start = fileoff(demo, 0x781f20)
    assert demo[start+128:start+160] == b'NOS'.ljust(32, b'\0')
    tag_old, tag_new = read('stock.squashfs', TAG_C), read('rootfs.squashfs', TAG_C)
    assert tag_new == zero_pdr(patch_m4b_cover(tag_old), TAG_C)
    assert changed[TAG_C] == dict(original_sha256=sha(tag_old), sha256=sha(tag_new))
    taglib_old, taglib_new = read('stock.squashfs', TAGLIB), read('rootfs.squashfs', TAGLIB)
    assert taglib_new == patch_id3_frames(taglib_old)
    assert changed[TAGLIB] == dict(original_sha256=sha(taglib_old), sha256=sha(taglib_new))
    for path in WEB:  # Wi-Fi transfer's page: English, folder uploads
        old, new = read('stock.squashfs', path), read('rootfs.squashfs', path)
        assert new == patch_web(path, old)
        if path.endswith('/jquery.fileupload.js'):
            assert re.search(rb'\bfile,\s*file\.uploadName \|\| file\.name\s*\);', new)  # raw filename in FormData.append
        assert changed[path] == dict(original_sha256=sha(old), sha256=sha(new))
    q2cgi = (ROOT/'assets/web/q2cgi').read_bytes()  # the safe file-manager CGI replaces all five stock CGIs
    for n in ('create', 'delete', 'list', 'download', 'upload'):
        path = 'usr/share/web/cgi-bin/%s.cgi' % n
        old, new = read('stock.squashfs', path), read('rootfs.squashfs', path)
        assert new == q2cgi
        assert changed[path] == dict(original_sha256=sha(old), sha256=sha(q2cgi))
    from build import segments
    tag_segment = segments(tag_new)[-1][1]
    assert tag_segment[0] == 1 and tag_segment[2] == 0x30000 and tag_segment[4:7] == (48, 48, 5)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix='.ttf') as font:
        font.write(read('stock.squashfs','release/assets/default/raw/fonts/default.ttf')); font.flush()
        for text,size,room in [('Q2',16,28),('12:59 PM',16,CLOCK_TEXT),('100%',inc('BATT_PCT_PX'),inc('BATT_PCT_W'))]:
            rendered=imagemagick('-font',font.name,'-pointsize',str(size),'label:'+text,'png:-',data=b'')
            assert png_header(rendered)[0]-1<=room,(text,size,room,png_header(rendered))
    # Now Playing's queue reads "Queue", Idle "Power" and standby/shutdown "Standby" (LABELS); the table's later offsets move with them and nothing else changes.
    strings = 'release/assets/default/raw/strings/en_US.bin'
    old, new = read('stock.squashfs', strings), read('rootfs.squashfs', strings)
    assert new == relabel(old)
    n = 2 * struct.unpack_from('<H', new, 2)[0]
    table = dict(zip(*[iter(new[o:new.index(b'\0', o)] for o in struct.unpack_from(f'<{n}I', new, 4))] * 2))
    assert [table[k] for k, _, _ in LABELS] == [v for _, _, v in LABELS] and table[b'powerm_sleep'] == b'Sleep Timer'
    # Settings icons: the audited 52px artwork, packaged as SET_ICON RGBA with the same transparency
    # and, on a plain background, the same average colour. Minimal greys them
    # as they load (theme_images.c ringnav_image_add: every disc MINIMAL_CHEVRON, glyphs white).
    def mean(png, bg):
        cmd = ['png:-', '-background', bg, '-flatten', '-format', '%[fx:mean.r],%[fx:mean.g],%[fx:mean.b]', 'info:']
        return [float(v) for v in imagemagick(*cmd, data=png).split(b',')]
    for name, digest in SETTINGS_ICONS.items():
        old, new = read('stock.squashfs', xx+name), read('rootfs.squashfs', xx+name)
        assert sha(old) == digest and png_header(old) == (SET_STOCK_ICON, SET_STOCK_ICON, 8, 6), name
        assert changed[xx+name] == dict(original_sha256=digest, sha256=sha(new)) and new == settings_icon(name, old), name
        assert png_header(new) == (SET_ICON, SET_ICON, 8, 6), name
        try: settings_icon(name, old[:-1] + b'x')
        except ValueError: pass
        else: raise AssertionError(f'{name}: accepted a changed icon')
        for bg in ('#000000', '#6e6e6e'):  # the list, and Classic's Graphite selection bar
            assert max(abs(a - b) for a, b in zip(mean(old, bg), mean(new, bg))) < 0.02, (name, bg)
        px = bytearray(imagemagick('png:-', '-depth', '8', 'rgba:-', data=new))
        sat = lambda i: max(px[i:i+3]) - min(px[i:i+3])
        disc = max([1] + [sat(i) for i in range(0, len(px), 4)])
        assert disc > 100, name  # a coloured disc to grey
        for i in range(0, len(px), 4): px[i:i+3] = bytes([255 - (255 - 0x77)*min(sat(i), disc)//disc])*3
        runtime = imagemagick('-size', f'{SET_ICON}x{SET_ICON}', '-depth', '8', 'rgba:-', '-define', 'png:color-type=6', 'png:-', data=bytes(px))
        values = mean(runtime, '#000000')  # Minimal's black list: neutral grey
        assert max(values) - min(values) < 0.001, name
    # q2video: an ELF with the stock binaries' ABI flags (nan2008, o32, mips32r2).
    helper = read('rootfs.squashfs', HELPER)
    assert sha(helper) == manifest['q2video_sha256'] and helper[:4] == b'\x7fELF'
    assert helper[36:40] == read('stock.squashfs', HELPER_LIKE)[36:40]
    # Rockbox's dual boot: q2boot likewise, and S90play differs from stock only in starting demo.
    boot = read('rootfs.squashfs', BOOT)
    assert sha(boot) == manifest['q2boot_sha256'] and boot[:4] == b'\x7fELF' and boot[36:40] == helper[36:40]
    from build import STARTUP
    starter = read('rootfs.squashfs', STARTUP)
    assert sha(starter) == manifest['q2startup_sha256'] and starter[:4] == b'\x7fELF' and starter[36:40] == helper[36:40]
    expected_start = read('stock.squashfs', S90PLAY).replace(*BOOT_HOOK)
    if manifest['dev']:
        remote = read('rootfs.squashfs', REMOTE)
        assert sha(remote) == manifest['q2remote_sha256'] and remote[:4] == b'\x7fELF'
        assert remote[36:40] == helper[36:40]
        expected_start = expected_start.replace(*REMOTE_HOOK).replace(*LOG_HOOK).replace(*WHEEL_LOG_HOOK)
        assert b'q2-wheel.log' in demo
    else:
        assert b'q2-wheel.log' not in demo and b'q2-wheel.log' not in expected_start  # a test build's diagnostic
        assert 'q2remote_sha256' not in manifest
        assert not (directory/'q2remote').exists()
        absent = subprocess.run(['unsquashfs', '-cat', str(directory/'rootfs.squashfs'), REMOTE],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert absent.returncode != 0, 'release rootfs contains q2remote'
    from build import MPRIS
    publisher = read('rootfs.squashfs', MPRIS)
    assert sha(publisher) == manifest['q2mpris_sha256'] and publisher[:4] == b'\x7fELF'
    for name in ('q2video', 'q2boot', 'q2startup', 'q2mpris', *(['q2remote'] if manifest['dev'] else [])):  # the stack guard
        assert re.search(r' UND __stack_chk_fail\b', run('readelf', '--dyn-syms', '-W', directory/name)), name
    assert read('rootfs.squashfs', S90PLAY) == expected_start
    assert read('rootfs.squashfs', S11LOGO) == read('stock.squashfs', S11LOGO).replace(*LOGO_HOOK)  # the card's logo, if saved
    # Card apps without root (build.py APP_UID): q2mount, executable, from the mdev script and USB storage's end, and
    # wpa_supplicant's saves 600
    from build import SD_MOUNT, SD_MOUNT_HOOK, WIFI_CONNECT, WPA_HOOK, PASSWD, PASSWD_HOOK, GROUP, GROUP_HOOK, Q2MOUNT, Q2MOUNT_SH, CARD_MOUNT_FMT, CARD_MOUNT_LINE
    assert read('rootfs.squashfs', SD_MOUNT) == read('stock.squashfs', SD_MOUNT).replace(*SD_MOUNT_HOOK)
    assert read('rootfs.squashfs', WIFI_CONNECT) == read('stock.squashfs', WIFI_CONNECT).replace(*WPA_HOOK)
    from build import THTTPD_CONF, THTTPD_HOOK
    conf = read('rootfs.squashfs', THTTPD_CONF)  # the transfer page's server: 16 requests at once, no log in RAM
    assert conf == read('stock.squashfs', THTTPD_CONF).replace(*THTTPD_HOOK)
    assert {b'cgilimit=16', b'logfile=/dev/null'} <= set(conf.split(b'\n')) and conf.count(b'logfile=') == 1
    for path, hook in ((PASSWD, PASSWD_HOOK), (GROUP, GROUP_HOOK)):  # APP_UID in audio for bluealsa's dbus policy
        assert read('rootfs.squashfs', path) == read('stock.squashfs', path).replace(*hook)
    from build import Q2WLAN, Q2WLAN_SH
    for path, script in ((Q2MOUNT, Q2MOUNT_SH), (Q2WLAN, Q2WLAN_SH)):
        assert read('rootfs.squashfs', path) == script
        mode = next(l for l in run('unsquashfs', '-lls', directory/'rootfs.squashfs', path).splitlines() if l.endswith('/'+path)).split()[0]
        assert mode.startswith('-rwx') and mode[9] == 'x', mode
    # No file of the image makes its caller root: stock's busybox was the one that did
    raised = [[l.split()[-1] for l in run('unsquashfs', '-lls', directory/image).splitlines() if 's' in l.split(' ')[0].lower()[1:]]
              for image in ('stock.squashfs', 'rootfs.squashfs')]
    assert raised == [['squashfs-root/bin/busybox'], []], raised
    assert demo[fileoff(demo, CARD_MOUNT_FMT):][:20] == CARD_MOUNT_LINE[1]
    assert read('rootfs.squashfs', BLUEALSA2) == read('stock.squashfs', BLUEALSA2).replace(*BT_KEEPALIVE)  # keep-alive 5 s, Receive Audio
    daemon = read('stock.squashfs', BLUETOOTHD)  # a connection the other side opens: 30 s to 1 s
    from build import patch_avrcp
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as tmp:
        expected = zero_pdr(patch_avrcp(pathlib.Path(tmp), daemon).replace(*BT_GRACE), BLUETOOTHD)
        installed = read('rootfs.squashfs', BLUETOOTHD)
        assert installed == expected and BT_GRACE[1] in installed
    check_avrcp(installed)
    check_replies(daemon, installed)
    check_codec_record(daemon, installed)
    check_link_loss(daemon, installed)
    check_reply_sizes(daemon, installed)
    old, new = read('stock.squashfs', BLUEALSA_APLAY), read('rootfs.squashfs', BLUEALSA_APLAY)
    assert new == patch_bt_receive(old)
    assert changed[BLUEALSA_APLAY] == dict(original_sha256=sha(old), sha256=sha(new))
    for card, address in ((0, 0x7879f0), (1, 0x7879cc)):  # bt_usb_output(0) for the jacks, (1) for USB
        assert demo.startswith(f'bluealsa-aplay -D plug:hw:{card} %s &\0'.encode(), fileoff(demo, address))
    # Limit changes to the A2DP sink default, DROP, skip silence, pause handling and the payload.
    from build import BT_DROP, BT_DROP_HANDLER, BT_DROP_PAYLOAD, BT_SILENCE_SITES, BT_SINK_DEFAULT, BT_SUSPEND_SITES, patch_bluealsa
    old, new = read('stock.squashfs', BLUEALSA), read('rootfs.squashfs', BLUEALSA)
    # PT_NOTE's header on: the payload's two LOADs, the headers between moved up one
    header = next(o for o, p in segments(old) if p[0] == 4)
    allowed = set(range(header, segments(old)[-1][0]+32))
    sites = BT_SILENCE_SITES + BT_SUSPEND_SITES
    for address, size in ((BT_DROP, 8), (BT_DROP_HANDLER, 8), (BT_SINK_DEFAULT[0], 4), *((a, 4) for a, *_ in sites)):
        off = fileoff(old, address)
        allowed.update(range(off, off+size))
    bare = zero_pdr(old, BLUEALSA)
    assert {i for i in range(len(old)) if bare[i] != new[i]} <= allowed
    assert new == zero_pdr(patch_bluealsa(old), BLUEALSA)
    assert segments(new)[-2][1][2] == BT_DROP_PAYLOAD
    # No program or library with a payload has memory that is both written and run.
    for path in ('release/bin/demo', 'usr/bin/hciplayer', BLUEALSA, BLUEALSA_APLAY, BLUETOOTHD, TAG_C):
        flags = [p[6] for _, p in segments(read('rootfs.squashfs', path)) if p[0] == 1]
        assert len(flags) > 2 and not any(f & 3 == 3 for f in flags), (path, flags)
    assert manifest['bluealsa_sha256'] == sha(new)
    from bluealsa import check as check_bluetooth_drop
    check_bluetooth_drop(directory)
    from build import SCROBBLE_CA
    assert read('rootfs.squashfs', SCROBBLE_CA) == (ROOT/'assets/scrobble-ca.pem').read_bytes()
    # Classic's bold ships, cut to what BOLD_RANGES lists
    from build import BOLD_TTF, CLASSIC_LIGHT_TTF, CLASSIC_LIGHT_NOTICE, FONT_NOTICES, bold_font, subset_font
    assert read('rootfs.squashfs', BOLD_TTF) == bold_font()[0]
    assert read('rootfs.squashfs', CLASSIC_LIGHT_TTF) == subset_font(ROOT/'assets/fonts/texgyreheros-bold.otf', 'Q2 Pod Classic Light', 'CLASSIC_LIGHT_RANGES', CLASSIC_LIGHT_NOTICE)[0]
    for name in FONT_NOTICES:
        assert read('rootfs.squashfs', 'release/assets/default/raw/fonts/' + name) == (ROOT/'assets/fonts'/name).read_bytes()
    # Centred Now Playing's page is English, as the iPod page is (english_ui)
    from ipod import PLAYING_STOCK
    stock_page = decode(read('rootfs.squashfs', 'release/assets/default/raw/ui/' + PLAYING_STOCK))
    assert not any(CJK.search(n[2].get('text', '')) for n in walk(stock_page))
    # its lyrics page follows the page's size, for full-screen lyrics (np_lyrics.c np_full)
    named = {n[2].get('name'): n[2] for n in walk(stock_page)}
    from ipod import NP_CENT_ART_Y, NP_CENT_SLIDE_H
    assert named['view_lrc']['self_layout'] == f'default(x=0,y={NP_CENT_ART_Y},w=100%,h=-20)'
    assert named['label_lyricmsg']['self_layout'] == f'default(x=0,y={(NP_CENT_SLIDE_H - 28) // 2},w=100%,h=28)'
    assert named['playing_page']['fullscreen'] == 'true'  # no status bar over it
    # Curly quotes draw the straight glyphs, ♡ takes ♥'s box and advance, and the letters stock lacks are
    # added (font_letters); other tables keep their stock bytes (head: its checksum), but for the added
    # glyphs' counts in hhea and maxp, and post, which keeps no names.
    from build import QUOTES, STOCK_LETTERS, font_quotes, font_letters, cut_font, cjk_keep, in_cjk, string_chars
    from fontTools.ttLib import TTFont
    # new is the font before the CJK cut (the glyph ids are stock's, plus the added ones); the cut is checked below
    stock_font = read('stock.squashfs', FONT)
    post = font_letters(font_quotes(stock_font))
    old, new = TTFont(io.BytesIO(stock_font)), TTFont(io.BytesIO(post))
    assert all(new.getGlyphID(new.getBestCmap()[c]) == old.getGlyphID(old.getBestCmap()[q]) for c, q in QUOTES.items())
    full, empty = (new.getBestCmap()[c] for c in (0x2665, 0x2661))
    g = new['glyf']
    assert new['hmtx'][empty] == new['hmtx'][full] == (old['hmtx'][old.getBestCmap()[0x2665]][0] + 32, g[full].xMin)
    assert abs(g[empty].xMin - g[full].xMin) <= 1 and abs(g[empty].xMax - g[full].xMax) <= 1
    assert abs(g[empty].yMin - g[full].yMin) <= 1 and abs(g[empty].yMax - g[full].yMax) <= 1
    letters = [u for lo, hi in STOCK_LETTERS for u in range(lo, hi + 1) if u not in old.getBestCmap()]
    assert len(letters) == 98 and set(map(ord, 'ȘșȚț')) <= set(letters)
    assert all(new['glyf'][new.getBestCmap()[u]].isComposite() for u in letters)
    assert new['maxp'].numGlyphs == old['maxp'].numGlyphs + len(letters)
    assert not any(hasattr(p, 'transform') for u in letters for p in new['glyf'][new.getBestCmap()[u]].components)
    assert all(new.reader[t] == old.reader[t] for t in old.reader.keys() if t not in ('cmap', 'head', 'glyf', 'loca', 'hmtx', 'hhea', 'maxp', 'post'))
    for t, grown in (('hhea', {'numberOfHMetrics'}), ('maxp', {'numGlyphs', 'maxComponentDepth', 'maxComponentElements', 'maxCompositeContours', 'maxCompositePoints'})):
        assert {k: v for k, v in vars(new[t]).items() if k not in grown} == {k: v for k, v in vars(old[t]).items() if k not in grown}
    # post 3.0: no glyph names, which stb_truetype never reads; stock's mapped glyphs keep their ids, the added ones follow
    assert new['post'].formatType == 3 and all(new.getGlyphID(new.getBestCmap()[u]) == old.getGlyphID(name)
                                               for u, name in old.getBestCmap().items() if u not in QUOTES)
    assert all(new.getGlyphID(new.getBestCmap()[u]) >= old['maxp'].numGlyphs for u in letters)
    # default.ttf is that font cut to the CJK characters cjk_keep keeps, and cjk.ttf the blocks' characters in full, both
    # with the name table whole; the build's CJK_DROPPED bitmap is checked where build.py makes it
    strings = set()
    for line in stock_listing:
        found = re.search(r'/raw/strings/(.+\.bin)$', line)
        if found: strings |= string_chars(read('stock.squashfs', 'release/assets/default/raw/strings/' + found.group(1)))
    assert read('rootfs.squashfs', FONT) == cut_font(post, cjk_keep(strings))
    assert (directory/'cjk.ttf').read_bytes() == cut_font(post, in_cjk)
    # The crash watchdog only sleeps longer; check_mem_thd returns on entry, so it never drops caches.
    old, new = read('stock.squashfs', WATCHDOG), read('rootfs.squashfs', WATCHDOG)
    assert new == old.replace(*WATCHDOG_SLEEP) and new != old
    for address, word, patched in DROP_CACHES:
        off = fileoff(stock, address)
        assert struct.unpack_from('<I', stock, off)[0] == word and struct.unpack_from('<I', demo, off)[0] == patched
    # The CUE parser's search for a time's last ':' (strrchr, jalr $25) is lyrics.c's, which always finds a place.
    from build import CUE_COLON
    off = fileoff(stock, CUE_COLON)
    assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_cue_colon'])
    # The stream threads' idle polls (usleep, jalr $25) park in tidal.c instead, which is the only way out of them.
    for address, name in STREAM_POLL_CALLS:
        off = fileoff(stock, address)
        assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
        assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols[name])
    # QPlay's insert and removal (bal, the place in $a0 from its delay slot) are netservice.c's, which check it against the queue.
    from build import QPLAY_INSERT, QPLAY_REMOVE
    for address, old, name in ((QPLAY_INSERT, 0x0411f184, 'ringnav_qplay_insert'), (QPLAY_REMOVE, 0x0411f10d, 'ringnav_qplay_remove')):
        off = fileoff(stock, address)
        assert struct.unpack_from('<2I', stock, off) == (old, 0x8fa4006c)
        assert struct.unpack_from('<2I', demo, off) == (jal(payload_symbols[name]), 0x8fa4006c)
    # Standby's and USB storage's unmount of the card (system, jalr $25) is system.c's, which waits for it.
    for address in CARD_UMOUNTS:
        off = fileoff(stock, address)
        assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
        assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_card_umount'])
    # SyncLink's replies compare the row asked for with the list's size unsigned, and make a row's texts with netservice.c's string.
    from build import SYNCLINK_ROWS, SYNCLINK_TEXT
    for old, sites in SYNCLINK_ROWS.items():
        for off in (fileoff(stock, site) for site in sites):
            assert (struct.unpack_from('<I', stock, off)[0], struct.unpack_from('<I', demo, off)[0]) == (old, old | 1)
    hi, lo = (struct.unpack_from('<I', demo, fileoff(stock, a))[0] for a, _ in SYNCLINK_TEXT)
    assert (hi >> 16, lo >> 16) == (0x3c02, 0x2442) and (hi << 16) + ((lo & 0xffff ^ 0x8000) - 0x8000) & 0xffffffff == payload_symbols['ringnav_text']
    # The transfer page's close (system, jalr $25, its killall of thttpd in $a0) is system.c's, which ends its uploads too.
    # Its open (toolsSystemd) is too, which starts thttpd as the card apps' user.
    from build import TRANSFER_CLOSE, TRANSFER_OPEN
    for address, name in ((TRANSFER_OPEN, 'ringnav_transfer_open'), (TRANSFER_CLOSE, 'ringnav_transfer_close')):
        off = fileoff(stock, address)
        assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
        assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols[name])
    # AirPlay's receiver starts as the card apps' user, not root (bal toolsSystemd, the command in $a0).
    from build import AIRPLAY_START
    off = fileoff(stock, AIRPLAY_START)
    assert struct.unpack_from('<2I', stock, off) == (0x04110000 | (0x5d3da4 - AIRPLAY_START - 4 >> 2), 0x2411ffff)
    assert struct.unpack_from('<2I', demo, off) == (jal(payload_symbols['ringnav_airplay_start']), 0x2411ffff)
    # The stream thread's copy of a Tidal URL (strcpy, jalr $25) is tidal.c's, which bounds it.
    off = fileoff(stock, TIDAL_URL_COPY)
    assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_tidal_url'])
    # ... and its look for the manifest's urls (cJSON_GetObjectItem, jalr $25) is too, for a manifest that is no JSON.
    from build import TIDAL_URLS
    off = fileoff(stock, TIDAL_URLS)
    assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_tidal_urls'])
    # The cover thread's copy of a task's name (strcpy, jalr $25) is coverflow_art.c's, which bounds it.
    from build import COVER_NAME_CALL
    off = fileoff(stock, COVER_NAME_CALL)
    assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_cover_name'])
    # The library lists' copy of the name looked up (strcpy, jalr $25, 16 bytes before the size) is tags.c's, which bounds it.
    from build import QUOTE_SIZES
    for capacity in (150, 300):
        for off in (fileoff(stock, site - 16) for site in QUOTE_SIZES[capacity]):
            assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
            assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols[f'ringnav_name_{capacity}'])
    # Tidal's API over https alone: stock asks three addresses over http, the login token in their headers.
    from build import TIDAL_HTTP
    for address, url in TIDAL_HTTP:
        off, end = fileoff(stock, address), fileoff(stock, address) + len(url) + 6
        assert stock[off:end] == b'http' + url + bytes(2) and demo[off:end] == b'https' + url + b'\0'
        assert stock[end:end+16] == demo[end:end+16]  # the string after it is stock's
    assert stock.count(b'http://api.tidal.com') == len(TIDAL_HTTP) and b'http://api.tidal.com' not in demo
    # Stock's status sync and cover pollers sleep through the dark usleeps (ui_loop.c).
    for address, name in DARK_POLLS:
        off = fileoff(stock, address)
        assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
        assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols[name])
    # A cover fetched by its address (curl_easy_setopt's timeout, jalr $25) is bounded in onlinematch.c.
    from build import COVER_GET_CALL
    off = fileoff(stock, COVER_GET_CALL)
    assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_http_options'])
    # The stack guard: each file that has it checks it, in the payload's own words
    from build import GUARDED
    from peq import UI_SOURCES
    bare = [n for n in GUARDED if '__stack_chk_fail' not in run('readelf', '-sW', directory/(f'{n}.o' if n in UI_SOURCES else f'{n[:-2]}.o'))]
    assert not bare and {'__stack_chk_guard', '__stack_chk_fail', 'guarded_main'} <= set(payload_symbols), bare
    # Export Playlists' exportPlayList (jalr $25) goes through playlist_art.c, which syncs what it wrote.
    from build import EXPORT_CALL
    off = fileoff(stock, EXPORT_CALL)
    assert struct.unpack_from('<I', stock, off)[0] == 0x0320f809
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_export'])
    # The encoder thread's ts_read call goes through ringnav_ts_read (playback.c wheel_sample).
    off = fileoff(stock, WHEEL_TS_READ[0])
    assert struct.unpack_from('<I', stock, off)[0] == WHEEL_TS_READ[1]
    assert struct.unpack_from('<I', demo, off)[0] == jal(payload_symbols['ringnav_ts_read'])
    # hciplayer's code (.text) differs from stock only in the VBR scan branch, now a nop, the 48 kHz EQ gates, the MQA mode's branch,
    # the ID3v2 walker calls, now id3_gain (MP3 ReplayGain), the pause and idle loops' futex waits and their wakes, gapless MP3 allocation/pre-filter/last-frame
    # hooks, the USB DAC buffer's two stores, now nops, the wired unmute calls, now the DAC release wait,
    # the DSF, DFF and ISO checks' stop stores, now hooks, and the preload's publish, its failure
    # stores, moved to its exit, and the cold path's clear of the same word; the forced EOF's store, now a hook;
    # the stores of the stop on the thread's other paths, the close handlers, the preload's open;
    # the FLAC seek's gate exit, empty probe, no-sync scan and near-the-end steps, the software mixer and the network waits and retries.
    from peq import STREAM_HOOKS, STREAM_WORDS
    from peq import MIXER_VOLUME, MIXER_WORDS, PCM16, PCM16_SCALE, VOLUME_FLOAT
    from peq import VBR_SCAN, EQ_RATE_GATES, MQA_OFF, ID3_CALLS, PAUSE_WAIT, CMD_DONE, IDLE_WAIT, MP3_ALLOC, MP3_FILTER, MP3_CLOSE, MP3_READ, MP3_FILL, USB_BUFFER, DAC_RELEASE, PROBE_STOP, EXIT_HOLD, PRELOAD_PUBLISH, PRELOAD_FAILED, PRELOAD_FAIL_STORES, COLD_CLEAR, FORCED_EOF, STOP_SITES, STOP_STORES, STOP_NOPS, STOP_FILL, PRELOAD_CLOSE, FLAC_GATE, SEEK_PACKET, SEEK_NOSYNC, SEEK_WORDS, FLAC_META_EOF, MEDIA_INFO_NULL
    old, new = read('stock.squashfs', 'usr/bin/hciplayer'), read('rootfs.squashfs', 'usr/bin/hciplayer')
    off = fileoff(old, VBR_SCAN)
    words = (*STREAM_WORDS, *EQ_RATE_GATES, *MIXER_WORDS, VOLUME_FLOAT, PCM16_SCALE, MQA_OFF, *USB_BUFFER, *PRELOAD_FAIL_STORES, *STOP_NOPS, *SEEK_WORDS, *FLAC_META_EOF, *MEDIA_INFO_NULL)
    gates = [fileoff(old, a) for a in (*(a for a, _, _ in (*words, *STREAM_HOOKS, *DAC_RELEASE, *PROBE_STOP, *STOP_SITES, *STOP_STORES, STOP_FILL, *PRELOAD_CLOSE, FORCED_EOF, EXIT_HOLD, PRELOAD_PUBLISH, PRELOAD_FAILED, COLD_CLEAR, FLAC_GATE, SEEK_PACKET, SEEK_NOSYNC)), *ID3_CALLS, MP3_ALLOC, MP3_FILTER, MP3_READ,
                                       IDLE_WAIT[0], PAUSE_WAIT[0], CMD_DONE[0], MIXER_VOLUME[0], PCM16[0])]
    # The FLAC fast paths (tools/peq.py flac_words, on by default) patch hciplayer's sync calls and LPC/output pointers.
    from peq import flac_words
    ps = symbols(directory/'peq'/'peq.elf')
    flac = flac_words(True, ps)
    gates += [fileoff(old, a) for a, _, _ in flac]
    # The entry's lui and addiu of main, now guarded_main's, whose object is one that has the stack guard.
    from peq import MAIN_HI, MAIN_LO
    gates += [fileoff(old, a) for a, _ in (MAIN_HI, MAIN_LO)]
    hi, lo = (struct.unpack_from('<I', new, fileoff(old, a))[0] for a, _ in (MAIN_HI, MAIN_LO))
    assert (hi >> 16, lo >> 16) == (0x3c04, 0x2484) and (hi << 16) + ((lo & 0xffff ^ 0x8000) - 0x8000) & 0xffffffff == ps['guarded_main']
    assert '__stack_chk_fail' in run('readelf', '-sW', directory/'peq/peq_player.c.o')
    # Lossy gapless: the window's room and the kept edit list.
    from peq import LAVF_PRIV, MOV_EDITS
    gates += [fileoff(old, a) for a, _, _ in (LAVF_PRIV, MOV_EDITS)]
    assert [struct.unpack_from('<I', new, fileoff(old, a))[0] for a, _, _ in (LAVF_PRIV, MOV_EDITS)] == [LAVF_PRIV[2], MOV_EDITS[2]]
    from peq import ADDRESSES, WEB_REPLIES, DECODERS_OUT, FORMATS_OUT, OLD_READERS, HLS_WEB, DSD_LENGTHS, SACD_OPEN, FLAC_COMMENTS, FLAC_JOINED, OGG_HEADERS, WMA_SIZES, PACKET_SIZES
    from player_streams import check_streams, check_registrations, check_flac_parser, check_dsd, check_packets
    for a, original_word, value in (*ADDRESSES, *WEB_REPLIES, *DECODERS_OUT, *FORMATS_OUT, *OLD_READERS, *HLS_WEB, *DSD_LENGTHS, *SACD_OPEN,
                                    *FLAC_COMMENTS, *FLAC_JOINED, *OGG_HEADERS, *WMA_SIZES, *PACKET_SIZES):
        at = fileoff(old, a)
        gates.append(at)
        assert struct.unpack_from('<I', old, at)[0] == original_word, hex(a)
        assert struct.unpack_from('<I', new, at)[0] == (jal(ps[value]) if isinstance(value, str) else value), hex(a)
    check_streams(old, new, ps)
    check_registrations(old, new, DECODERS_OUT, FORMATS_OUT)
    check_flac_parser(old, new)
    check_dsd(new, ps)
    check_packets(old, new)
    differ = [i for i in range(0x3e40, 0x485250) if old[i] != new[i]]
    assert set(differ) <= {*range(off, off+4), *(i for g in gates for i in range(g, g+4))} and not any(new[off:off+4])
    assert [struct.unpack_from('<I', new, fileoff(old, a))[0] for a, _, _ in words] == [p for _, _, p in words]
    assert [struct.unpack_from('<I', new, fileoff(old, a))[0] for a, _, _ in flac] == [p for _, _, p in flac]
    assert {struct.unpack_from('<I', new, fileoff(old, a))[0] for a in ID3_CALLS} == {jal(ps['id3_gain'])}
    for address, value in ((IDLE_WAIT[0], jal(ps['hci_idle_wait'])),
                           (MIXER_VOLUME[0], jal(ps['mixer_volume'])),
                           (PAUSE_WAIT[0], jal(ps['hci_pause_wait'])), (CMD_DONE[0], jal(ps['hci_command'])),
                           (MP3_ALLOC, jal(ps['mp3_private_alloc'])),
                           (MP3_FILTER, jal(ps['mp3_filter_entry'])), (MP3_CLOSE, ps['mp3_close']),
                           (MP3_FILL, ps['mp3_fill']),
                           *((a, jal(ps[name])) for a, _, name in (*STREAM_HOOKS, *DAC_RELEASE)),
                           *((a, j(ps[name])) for a, _, name in (*PROBE_STOP, STOP_FILL, *PRELOAD_CLOSE, PRELOAD_PUBLISH, FLAC_GATE, SEEK_PACKET, SEEK_NOSYNC)),
                           *((a, jal(ps[name])) for a, _, name in (*STOP_SITES, *STOP_STORES, FORCED_EOF, EXIT_HOLD, PRELOAD_FAILED, COLD_CLEAR))):
        assert struct.unpack_from('<I', new, fileoff(old, address))[0] == value
    # Include every excluded UI screen and saved-preference defaults in byte parity checks.
    paths = [l.removeprefix('squashfs-root/') for l in stock_listing
             if ('/raw/ui/' in l or '/raw/styles/' in l) and l.endswith('.bin') or l.endswith('/config.ini')]
    names = set(run('unsquashfs', '-l', directory/'rootfs.squashfs').splitlines())
    assert not {'squashfs-root/'+xx+name for name in ('store.png', 'store.list')} & names
    # Light Mode's splash ships with the default logo only (build.py LOGO_HOOK)
    light = (ROOT/'assets/boot-logo-light.jpg').read_bytes()
    default = manifest['logo_sha256'] == sha((ROOT/'assets/boot-logo.jpg').read_bytes())
    assert ('squashfs-root/'+LOGO_LIGHT in names) == default and (not default or read('rootfs.squashfs', LOGO_LIGHT) == light)
    assert not {'squashfs-root/'+rel for rel in STOCK_EQ} & names, 'Stock EQ assets remain'
    # Album Wall, the spectrum and the VU meter: their pages and images are gone, and no page that ships names what opened them
    assert not {'squashfs-root/'+rel for rel in STOCK_PAGES} & names and {'squashfs-root/'+rel for rel in STOCK_PAGES} <= set(stock_listing)
    for rel in (n.removeprefix('squashfs-root/') for n in names if '/raw/ui/' in n and n.endswith('.bin')):
        assert not re.search(rb'img_spectrum|img_vu|img_coverflow|label_coverflow', read('rootfs.squashfs', rel)), rel
    # The Library's rows, stock's and list_row_core's alike, draw each local_* icon centred in one 52px
    # box (x 8): each disc's alpha-weighted centre must sit on its image's.
    for rel in sorted(n.removeprefix('squashfs-root/') for n in names if n.startswith('squashfs-root/'+xx+'local_')):
        png = read('rootfs.squashfs', rel)
        w, h = png_header(png)[:2]
        alpha = imagemagick('png:-', '-alpha', 'extract', '-depth', '8', 'gray:-', data=png)
        off = [sum(a*(i % w if axis else i // w) for i, a in enumerate(alpha))/sum(alpha) - ((w if axis else h)-1)/2 for axis in (1, 0)]
        assert max(map(abs, off)) < 0.5, (rel, off)
    # The carousel's images stay (and its arrows); the Coverflow and Shortcut cards' are added.
    assert {'squashfs-root/release/assets/default/raw/images/xx/'+n for n in ICONS + ['menu_music.png', 'menu_left.png', 'menu_right.png']} <= names
    # Colours the firmware will paint (inline style props, else the theme entry for the widget's style):
    # no screen may gain a light background or border, or dark text, that stock did not already paint.
    def palette(path):
        return {(w, s, p): v.hex() for w, s, state, p, _, v in style_props(read(path, 'release/assets/default/raw/styles/default.bin'))
                if state == 'normal' and p in ('bg_color', 'border_color', 'text_color')}
    themes = palette('stock.squashfs'), palette('rootfs.squashfs')
    def painted(root, theme):
        out = set()
        for kind, _, props, _ in walk(root):
            style = props.get('style', 'default')
            for p in ('bg_color', 'border_color', 'text_color'):
                v = props.get('style:normal:'+p, '').lstrip('#').lower() or theme.get((kind, style, p))
                if v: out.add((kind, props.get('name', ''), p, v if len(v) == 8 else v+'ff'))
        return out
    def luma(v): return sum(k*int(v[i:i+2], 16) for k, i in ((0.2126, 0), (0.7152, 2), (0.0722, 4))) / 255
    def jarring(c):
        kind, _, p, v = c
        if int(v[6:], 16) <= 0x40: return False
        return luma(v) < 0.25 if p == 'text_color' else luma(v) > 0.35 and kind != 'image'
    # iPod: text and icons must clear the glass's rounded corners (ipod.CORNER_R); backgrounds,
    # bars and full-bleed art may reach into them. Content is a label's font-high band, an image drawn centred at its
    # size, a slider's bar, else the widget; the window clips it, and row layouts place their children.
    # List rows scroll, so only fixed widgets are checked.
    fonts = {(w, s): int.from_bytes(v, 'little') for w, s, state, p, _, v in style_props(
        read('rootfs.squashfs', 'release/assets/default/raw/styles/default.bin')) if state == 'normal' and p == 'font_size'}
    @functools.cache
    def image_size(name):
        try: return struct.unpack('>II', read('rootfs.squashfs', f'release/assets/default/raw/images/xx/{name}.png')[16:24])
        except subprocess.CalledProcessError: return None
    def content(kind, props, x, y, w, h):
        if kind in ('label', 'hscroll_label'):
            size = int(props.get('style:normal:font_size') or fonts.get((kind, props.get('style', 'default')), 18))
            return x, y if props.get('style:normal:text_align_v') == 'top' else y + (h - size) // 2, w, size
        if kind == 'slider':
            bar = int(props.get('bar_size', h))
            return x, y + (h - bar) // 2, w, bar
        if kind == 'progress_bar': return x, y, w, h
        name = props.get('image') or props.get('style:normal:bg_image')
        if kind not in ('image', 'gif', 'image_animation') or not name: return None
        draw = props.get('draw_type') if 'image' in props else props.get('style:normal:bg_image_draw_type', 'center')
        if draw == 'fill': return None  # full-bleed art, like a background: the glass rounds its corners
        size = image_size(name) if draw == 'center' else None
        return (x + (w - size[0]) // 2, y + (h - size[1]) // 2, *size) if size else (x, y, w, h)
    def corners(short, n, x0, y0, window, slot=None):
        kind, (x, y, w, h), props, children = n
        if props.get('visible') == 'false' or kind in ('list_item', 'table_row'): return  # hidden, or rows that scroll
        x, y, w, h = slot or (x, y, w, h)
        if at := re.match(r'default\(x=(-?\d+),y=(-?\d+),', props.get('self_layout', '')):
            x, y = int(at[1]), int(at[2])
        x, y = x0 + x, y0 + y
        if box := content(kind, props, x, y, w, h):
            bx, by, bw, bh = box
            top, bottom = max(by, window[0]), min(by + bh, window[1])
            inset = max(corner_inset(top), corner_inset(bottom))
            assert bx + bw <= 0 or bx >= 375 or top >= bottom or inset <= bx and min(bx + bw, 375) <= 375 - inset, (
                short, props.get('name'), box, inset)
        slots, row = {}, re.fullmatch(r'default\(r=1,c=0,(a=right,)?xm=(\d+),s=(\d+)\)', props.get('children_layout', ''))
        if row:  # AWTK's row layout, every child shown
            gap, cx = int(row[3]), int(row[2])
            if row[1]: cx = w - cx - sum(c[1][2] for c in children) - gap * (len(children) - 1)
            for c in children:
                slots[id(c)] = (cx, 0, c[1][2], h)
                cx += c[1][2] + gap
        for c in children: corners(short, c, x, y, window, slots.get(id(c)))
    for rel in paths:
        if rel in STOCK_EQ + STOCK_PAGES: continue
        original, new = read('stock.squashfs', rel), read('rootfs.squashfs', rel)
        if '/raw/ui/' in rel and new[:4] == bytes.fromhex('12122211'):
            now = painted(decode(new), themes[1])
            bad = [c for c in now - painted(decode(original), themes[0]) if jarring(c)
                   and (c[2] != 'text_color' or c[0] in ('label', 'hscroll_label', 'button', 'edit', 'tab_button'))]
            # The rows are transparent, so a light list container stock hid behind them would show.
            bad += [c for c in now if c[2] == 'bg_color' and jarring(c)
                    and c[0] in ('list_view', 'list_item', 'scroll_view', 'table_view', 'table_client', 'view')]
            assert not bad, (rel, bad)
        if rel not in changed:
            assert new == (default_config(original) if rel == DEFAULT_CONFIG else original), rel
            assert rel != DEFAULT_CONFIG or new.endswith(b'NAVHIDE=0\n'), rel  # a save's new section starts its own line
            continue
        assert changed[rel] == dict(original_sha256=sha(original), sha256=sha(new))
        if '/raw/styles/' in rel:
            audit = AUDIT['styles'][rel.split('/raw/styles/')[1]]
            assert new == patch_style(original, audit) and len(new) == len(original)
            wrong = [*audit['edits'][0][:3], 'ffffffff', *audit['edits'][0][4:]]
            try:
                patch_style(original, dict(audit, edits=[wrong]))
                raise AssertionError('Accepted a wrong old style value')
            except ValueError:
                pass
            continue
        if '/raw/images/' in rel:
            name=rel.rsplit('/',1)[-1]
            if name in STATUS_ICONS:
                assert new == status_icon(name, original)
                assert png_header(new) == (14 if name.startswith('bar_wifi') else 42 if name.startswith('bar_bt') else 12, 16, 8, 6)
            elif name in QUIET_ICONS:
                assert sha(original)==QUIET_ICONS[name] and new==quiet_icon(name,original)
                assert png_header(new)==(28,28,8,6)
            else: assert name in SETTINGS_ICONS and new==settings_icon(name,original)
            continue
        short = rel.split('/raw/ui/')[1]
        edited = patch_asset(short, original) if short in patched_ui or short in STOCK_ROWS else original
        assert new == (english_ui(short, edited) if short in chinese else edited), short
        if short not in patched_ui:
            continue
        if short in chinese:  # the checks below are of the edits: compare with stock given in English
            original = english_ui(short, original)
        if short == 'dialog/addplaylist_dialog.bin':
            expected = decode(original)
            expected[3][0][3][0][2]['sensitive'] = 'true'
            assert decode(new) == expected
            continue
        root = decode(new)
        if short in SETTINGS_SLIDERS:
            before = {n[2].get('name'): n for n in walk(decode(original))}
            assert not [n for n in walk(root) if n[0] == 'image' and n[2].get('image')]  # no endpoint glyphs
            gone = [n for n in walk(root) if n[2].get('name') in before and before[n[2]['name']][2].get('image')]
            assert len(gone) == 2 and all(n[1][2:] == [0, 0] and n[1][:2] == before[n[2]['name']][1][:2] for n in gone)
            for n in walk(root):
                if n[0] == 'slider':
                    props = n[2]
                    old = before[props['name']]
                    assert n[1] == old[1] and props['bar_size'] == '8'
                    assert not [k for k in props if k.endswith((':bg_image', ':fg_image', ':icon', ':y_offset'))]
                    assert props['style'] == 's_ipod_progress'
                    for state in ('normal', 'pressed', 'over', 'disable', 'focused'):
                        assert props[f'style:{state}:bg_color'] == '#1c1c1c'
                        assert props[f'style:{state}:fg_color'] == '#6e6e6e'
                        assert props[f'style:{state}:round_radius'] == '4'
                        assert props[f'style:{state}:border_color'] == '#00000000'
                    assert {k: v for k, v in props.items() if not k.startswith('style') and k != 'bar_size'} == {
                        k: v for k, v in old[2].items() if not k.startswith('style') and k != 'bar_size'}
                    continue
                if n[2].get('name') in ('img_add', 'img_dec'):
                    assert n == before[n[2]['name']]  # ranges, touch and wheel controls stay stock
        if short == VOLUME:  # Hidden before the first paint, including transition snapshots; no border, paper in Light Mode.
            plain = decode(original); del plain[2]['highlight']
            plain[2].update({f'style:{s}:border_color': '#00000000' for s in ('normal', 'disable', 'focused')})
            for child in plain[3]: child[2]['visible'] = 'false'
            assert root == plain
            continue
        # Browsing, settings and the PEQ editor slide; Home, Now Playing, the bar and dialogs don't.
        slides = short not in (HOME_PAGE, STATUS_BAR, PLAYING_PAGE, QUICK_SETTINGS, CONFIRM, BIGCOVER)
        assert root[2].get('anim_hint') == (SLIDE if slides else None), short
        # screen coordinates: the bar, full-screen dialogs (quick settings slides down from -320), windows
        origin, window = {STATUS_BAR: (0, (0, SET0.bar)), QUICK_SETTINGS: (320, (0, 320)), CONFIRM: (0, (0, 320)),
                          BIGCOVER: (0, (0, 320))}.get(short, (SET0.bar, (SET0.bar, 320)))
        corners(short, root, 0, origin, window)
        if short == QUICK_SETTINGS:  # iPod only: the stock 4x2 grid, even label areas, a slim brightness track
            menu, light = root[3]
            icons = [n for n in menu[3] if n[0] == 'image']; labels = [n for n in menu[3] if n[0] == 'label']
            assert len(icons) == len(labels) == 8 and menu[1][1] >= QS_TOP
            assert sorted({n[1][0] for n in icons}) == sorted({n[1][0] for n in decode(original)[3][0][3] if n[0] == 'image'})
            for icon, label in zip(icons, labels):
                x, y, w, h = icon[1]
                # The same 16px two-line area, top-aligned, centred under its icon and clear of the next row.
                assert label[1] == [x + (w - QS_LABEL_W) // 2, y + h + QS_LABEL_GAP, QS_LABEL_W, QS_LABEL_H]
                assert label[2]['style'] == 's_label_white16c' and label[2]['style:normal:text_align_v'] == 'top'
                assert 2 * (16 + 2) <= QS_LABEL_H and label[2]['line_wrap'] == label[2]['word_wrap'] == 'true'
            assert {n[1][1] for n in icons} == {0, QS_PITCH}
            slider, dim, bright = light[3]
            assert light[1][1] == menu[1][1] + menu[1][3] + QS_ROW_GAP and light[1][1] + light[1][3] <= 320 - 16
            assert slider[2]['bar_size'] == str(QS_BAR) and slider[1][3] == QS_TOUCH >= 44 and slider[2]['slide_with_bar'] == 'true'
            assert not [k for k in slider[2] if k.endswith((':bg_image', ':fg_image', ':icon'))]
            assert slider[2]['style'].encode() not in read('rootfs.squashfs', 'release/assets/default/raw/styles/default.bin')
            assert dim[1][0] == QS_EDGE and bright[1][0] + bright[1][2] == 375 - QS_EDGE and dim[2]['image'] == 'drop_lighleft'
            assert dim[1][0] + QS_SUN < slider[1][0] and slider[1][0] + slider[1][2] < bright[1][0]
            continue
        if short == CONFIRM:  # iPod only: the stock pair as two full-width text rows under the prompt
            cancel, enter = root[3]
            assert [n[0] for n in root[3]] == ['button', 'button'] and [n[2]['name'] for n in root[3]] == ['img_cancel', 'img_enter']
            assert cancel[1] == [0, 208, 375, 48] and enter[1] == [0, 256, 375, 48] and enter[1][1] + enter[1][3] <= 320
            assert [n[2]['text'] for n in root[3]] == ['Cancel', 'OK']
            continue
        if short == BIGCOVER:  # iPod only: a centred square of art clear of the glass (corners above), the name on its foot
            art, shade, title = root[3]
            x, y = (375 - BC_ART) // 2, (320 - BC_ART) // 2
            assert root[2] == decode(original)[2] and art[2]['image'] == 'default_bigcover' and art[2]['draw_type'] == 'scale_auto'
            assert art[1] == [x, y, BC_ART, BC_ART] and art[2]['self_layout'] == f'default(x={x},y={y},w={BC_ART},h={BC_ART})'
            assert abs((375 - x - BC_ART) - x) <= 1 and 320 - y - BC_ART == y and BC_ART > 280  # centred, and still most of the height
            assert (375 - BC_ART - 2) // 2 < corner_x((320 - BC_ART - 2) // 2, BC_ART + 2)  # the largest that clears
            assert shade[1] == [x, y + BC_ART - 50, BC_ART, 50] and shade[2] == decode(original)[3][1][2]
            assert title[1] == [x + BC_TITLE_PAD, y + BC_ART - 50 + 11, BC_ART - 2 * BC_TITLE_PAD, 28] and title[2] == decode(original)[3][2][2]
            continue
        if short == HOME_PAGE:  # eight rows with the stock names, beside the art; bytes equal patch_asset above
            art, (lv, lg, _, [sv]), (sl, sg, sp, [ss]), *carousel = root[3]
            assert lv == 'list_view' and sv[0] == 'scroll_view' and art[2]['name'] == 'img_homeart'
            # The Settings list: stock's Playback and System setting rows (stock binds them; their
            # labels are literal), hidden in the list's place until Home's Settings row slides it in.
            assert sl == 'list_view' and sp['name'] == 'list_view_homeset' and sp['visible'] == 'false'
            assert sg == [0, HOME_TOP, HOME_LIST_W, 2*SET0.home_row] and [r[2]['name'] for r in ss[3]] == ['btn_playset', 'btn_sysset']
            assert [r[3][1][2]['name'] for r in ss[3]] == ['img_playset', 'img_sysset'] and [r[3][0][2]['text'] for r in ss[3]] == ['Playback', 'System']
            # The art fills the right panel below the status bar; the payload fits and crops it.
            assert art[0] == 'image' and art[1] == [0, 0, 375, BOTTOM] and art[2]['draw_type'] == 'fill' and HOME_LIST_W == 375
            assert all(v == '#00000000' for k,v in root[3][1][2].items() if k.startswith('style:'))
            assert [r[2]['name'] for r in sv[3]] == ['btn_'+n for n in HOME_ROWS] and HOME_ROWS[2] == 'coverflow'
            for name, (_, _, _, (label, image)) in zip(HOME_ROWS, sv[3]):
                ours = HOME_OURS.get(name, name)  # stock V1.39 binds img_coverflow and translates label_coverflow: ours are named apart
                assert label[2]['name'] == ('label_library' if name == 'localmusic' else 'label_'+ours)
                assert image[2] == {'name': 'img_'+ours, 'clickable': 'true'}
                # Labels end before the chevron's glyph; longer ones scroll (only_focus) or end in an ellipsis.
                assert label[1][0] + label[1][2] == image[1][2] - HOME_LABEL_END and label[1][2] >= 100
                assert label[2]['only_focus'] == 'true' and label[2]['ellipses'] == 'true'
            assert [r[3][0][2].get('text') for r in sv[3]] == [None, 'Library', 'Cover Flow', None, 'Rockbox', None, None, 'Settings']
            assert lg == [0, HOME_TOP, HOME_LIST_W, 7*SET0.home_row] and HOME_TOP + 7*SET0.home_row <= BOTTOM - HOME_TOP
            # Home: Carousel's: stock's carousel and arrows after the lists, hidden and taking no taps
            # until chosen (coverflow_home_layout); its cards stock's in their places, Library's label
            # literal, Coverflow's after it and the Shortcut's after Folder on their own images.
            stock_root = decode(original)
            assert [n[2]['name'] for n in carousel] == ['slide_menu', 'img_left', 'img_right']
            for n, old in zip(carousel, stock_root[3]):
                assert n[:2] == old[:2] and n[2] == {**old[2], 'visible': 'false', 'sensitive': 'false'}
            slide = carousel[0]
            assert [c[2]['name'] for c in slide[3]] == ['btn_'+n for n in ('playing', 'localmusic', 'coverflow', 'folder', 'rockbox', 'stream', 'playset', 'sysset')]
            assert [c[3][1][2].get('text') for c in slide[3]] == [stock_root[3][0][3][0][3][1][2]['text'], 'Library', 'Cover Flow', None, 'Rockbox', None, None, None]
            for card in slide[3]:
                image, icon = card[3][0][2], 'menu_' + card[2]['name'][4:].replace('localmusic', 'music')
                assert image['name'] == 'img_' + HOME_OURS.get(card[2]['name'][4:], card[2]['name'][4:])
                assert {v for k, v in image.items() if k.endswith(':bg_image')} == {icon, icon + 'down'}
            dot = inc('HOME_DOT_X'), inc('HOME_DOT')
            assert HOME_TEXT_X == sum(dot) + inc('HOME_DOT_GAP')
            # The dot and the labels clear the bottom row's corner.
            assert dot[0] >= corner_x(SET0.bar + HOME_TOP + 6*SET0.home_row + (SET0.home_row - dot[1])//2, dot[1])
            assert HOME_TEXT_X >= corner_x(SET0.bar + HOME_TOP + 6*SET0.home_row + 9, 20)
            # Split (coverflow_home_layout) gives the menu half the screen, the art the rest;
            # Split's glyph ends 13px before the art, as in the Home concept.
            assert inc('HOME_SPLIT_W') == 375 // 2
            assert inc('CHEVRON_W') - 30 - inc('HOME_CHEVRON_SHIFT') == 13
            assert inc('HOME_MODERN_TEXT_X') >= corner_x(SET0.bar + HOME_TOP + 6*SET0.home_row + 9, 20)
            # Modern's labels stop short of Split's glyph (x 20 to 30 of list_into) and Full's.
            for row, shift in ((inc('HOME_SPLIT_W'), inc('HOME_CHEVRON_SHIFT')), (inc('HOME_MODERN_ROW'), inc('HOME_FULL_CHEVRON_SHIFT'))):
                assert row - inc('HOME_MODERN_LABEL_END') + 5 <= row - inc('CHEVRON_W') + shift + 20
            continue
        if short == STATUS_BAR:  # iPod only: play state left, title between, four icons right
            left, right, *rest = root[3]
            assert all(root[2][f'style:{s}:border_color'] == '#00000000' for s in ('normal', 'disable', 'focused'))  # Light Mode: no paper line
            assert [n[2]['name'] for n in left[3]] == STATUS_LEFT and [n[2]['name'] for n in right[3]] == STATUS_RIGHT
            title = rest.pop()
            assert title[0] == 'hscroll_label' and title[2]['name'] == 'label_clock'
            x, _, w, _ = title[1]
            assert x + w/2 == 375/2 and w >= CLOCK_MIN  # centred on the screen, clear of both groups (corners below)
            assert x >= corner_x((SET0.bar - 20) // 2, 20)
            assert title[2]['style:normal:font_size'] == '16'
            assert all(v[2]['children_layout'].endswith(f'xm={STATUS_MARGIN},s={inc("STATUS_GAP")})') for v in (left, right))
            idle = rest.pop()
            assert idle[1] == [STATUS_MARGIN, 0, 28, SET0.bar] and idle[2]['text'] == 'Q2' and idle[2]['visible'] == 'false'
            assert idle[2]['style:normal:font_size'] == '18' and STATUS_MARGIN >= corner_x(6, 18)
            assert STATUS_MARGIN + 28 < x
            assert [n[2]['name'] for n in rest] == STATUS_HIDDEN and all(n[1][0] + n[1][2] < 0 for n in rest)
            # The Battery setting's percentage and payload battery start hidden (status_bar.c bar_sync).
            pct, slot = right[3][2:4]
            assert pct[1][2] == inc('BATT_PCT_W') and pct[2]['visible'] == 'false' and pct[2]['style:normal:text_align_h'] == 'right' and pct[2]['style:normal:font_size'] == str(inc('BATT_PCT_PX'))
            assert slot == ['view', [0, 0, inc('BATT_BODY_W') + inc('BATT_NUB_W') + inc('BATT_GAP') + inc('BATT_PCT_W'), 0], {'name': 'view_battery', 'visible': 'false'}, []]
            continue
        if short == PLAYING_PAGE:  # see the sketch in docs/ipod.md
            named = {n[2].get('name'): n for n in walk(root)}
            # stock names kept, but the two buttons that open its spectrum and VU pages, which Q2 Pod does not offer
            assert {n[2].get('name') for n in walk(decode(original))} - set(named) == {'img_spectrum', 'img_vu'}
            assert [n[2].get('name') for n in root[3]] == ['view_buttons', 'label_playtime', 'label_playlen', 'label_ipod_remain',
                                                           'slide_view_view', 'slider_play', 'img_repeata', 'img_repeatb', 'image_wait']
            pos = named['label_ipod_pos'][1]
            assert pos[0] + pos[2] == named['img_more'][1][0] and named['img_return'][1][0] < 0
            assert not {'img_fav', 'img_playmode'} & {n[2].get('name') for n in named['view_buttons'][3]}
            assert named['img_more'][1][1:] == [0, 50, 40]
            album = named['view_album'][3]
            assert [n[2]['name'] for n in album] == ['img_cover', 'img_playstate', 'scrlabel_title', 'scrlabel_artist', 'label_ipod_album',
                                                     'label_ipod_quality', 'img_playmode', 'img_fav']
            # 16px outer margins, 12px from the art to the text, the text column 165px wide; the title larger.
            # Order and favourite glyphs level with the art's foot (frames NP_ICON_PAD lower); favourite centred below More. The art's gap to
            # the dots below (y 182) matches its gap to "3 of 12"'s text above.
            assert [n[1] for n in album] == [[16, 2, 166, 166], [39, 25, 120, 120], [194, 18, 165, 28], [194, 52, 165, 22], [194, 80, 165, 22],
                                             [194, 108, 165, 22], [247, 133, 50, 50], [303, 133, 50, 50]]
            assert album[5][2]['visible'] == 'false'  # a card theme's quality line, until a rule places it
            assert album[-1][1][0] == named['img_more'][1][0] and album[-1][1][2] == named['img_more'][1][2] == 50
            assert album[-1][1][0] - (album[-2][1][0] + album[-2][1][2]) == 6 and 80 + 22 < 118 + 13
            assert album[1][2]['opacity'] == '0'  # playback gestures retain their original target
            assert album[2][2]['style:normal:font_size'] == '22' and album[3][2]['style:normal:font_size'] == '18'
            for node, color in ((album[3], '#CCCCCC'), (album[4], '#BBBBBB')):
                assert {v for k, v in node[2].items() if k.endswith(':text_color')} == {color}
            assert pos[0] == NP_POS_X and album[0][1][0] == NP_MARGIN and 375 - 16 == album[2][1][0] + album[2][1][2]
            # Distinct bands: top row, art, page dots, bar (A-B markers y 250 to 260), then the times.
            dots = named['slide_indicator1'][1]
            assert NP_TOP + 10 + 166 < NP_TOP + dots[1] and NP_TOP + dots[1] + 10 < NP_BAR[1] - 1
            # The dots' own anchor, the slide_view's centre: stock's, with none, followed a swipe's offset.
            anchor = named['slide_indicator1'][2]
            assert anchor['anchor_x'] == f'{375 // 2 - dots[0]}px' and anchor['anchor_y'] == '0px' and 0 < dots[3] // 2
            assert named['slide_view'][1] == [0, 0, 375, 186]
            # The lyrics page (patch/lyrics.c): its rows span the page, a LYRIC_SLOT each after a blank one,
            # three to its 178px; the text, LYRIC_X in, clears the glass's corners, as the art does.
            lrc, slot = named['view_lrc'][3][0][2], inc('LYRIC_SLOT')
            assert named['view_lrc'][2]['self_layout'] == 'default(x=0,y=0,w=375,h=178)' and 3 * slot <= 178 < 4 * slot
            assert lrc['self_layout'] == 'default(x=0,y=0,w=100%,h=100%)' and lrc['children_layout'] == f'list_view(x=0,y={slot},s=0)'
            assert inc('LYRIC_X') == NP_MARGIN >= corner_x(SET0.bar + NP_TOP, 178)
            slider = named['slider_play']
            assert slider[1] == [NP_BAR[0], 233, NP_BAR[2], NP_TOUCH] and NP_TOUCH >= 44
            assert slider[2]['bar_size'] == '4' and slider[2]['slide_with_bar'] == 'true'
            assert slider[1][1] + (slider[1][3] - int(slider[2]['bar_size'])) // 2 == NP_BAR[1]
            assert NP_TOP + dots[1] + dots[3] < slider[1][1]  # page swipes and seeking have separate targets
            assert not [k for k in slider[2] if k.endswith((':bg_image', ':fg_image', ':icon'))]
            assert {v for k, v in slider[2].items() if k.endswith('_color')} == {'#1c1c1c', '#6e6e6e', '#00000000'}
            assert all(slider[2][f'style:{s}:border_color'] == '#00000000' for s in ('normal','pressed','over','disable','focused'))
            assert {v for k, v in slider[2].items() if k.endswith(':round_radius')} == {'2'}  # a slim line
            # No theme style of that name, so no thumb icon: stock fills exactly to the value.
            assert slider[2]['style'].encode() not in read('rootfs.squashfs', 'release/assets/default/raw/styles/default.bin')
            played, remain = (named[n][1] for n in ('label_playtime', 'label_ipod_remain'))
            assert played[1:] == remain[1:] == [265, 80, 16] and played[0] == 375 - remain[0] - 80 and 250 + 10 < 265
            assert named['label_playlen'][2]['visible'] == 'false'
            assert {v for n in ('label_playtime', 'label_ipod_remain') for k, v in named[n][2].items() if k.endswith(':text_color')} == {'#AAAAAA'}
            # Stock places the A-B markers at y 250 and x = 50 + t * 290 / length; iPod's follow its bar.
            assert [int.from_bytes(demo[fileoff(demo, a):fileoff(demo, a)+4], 'little') for a in (0x53f5a8, 0x53f5c0)] == [
                0x24020000 | NP_BAR[2], 0x24420000 | NP_BAR[0]]
            continue
        if short == ARTIST_PAGE:
            assert [n[2]['value'] for n in walk(root) if n[0] == 'pages'] == ['1'], 'Artist page must show Albums'
        if short in AUDIT['slide_only'] or short in TOOLBAR_SWITCHES:
            # Only the hint and settings slider styling change.
            root[2].pop('anim_hint')
            kept = decode(original)
            slider_plain(short, kept)
            assert root == kept, short
            continue
        nav = next(n for n in root[3] if n[2].get('name') == 'view_navbar')
        if short in NAVBAR_ONLY:  # content moves up 50; lists hold four whole SET_ROW rows from SET_TOP
            for old, node in zip(decode(original)[3], root[3]):
                if node is nav: continue
                if node[0] == 'list_view':
                    assert node[1] == [0, SET_TOP, 375, SET_ROWS * SET_ROW] and SET_TOP + SET_ROWS * SET_ROW <= BOTTOM, short
                    assert node[2] == {**old[2], 'default_item_height': str(SET_ROW)} and node[3] == old[3], short
                    continue
                assert node[1][1] == old[1][1] - 50 and node[1][3] == old[1][3] and node[2] == old[2], short
        if short == 'localmusic/playlist_page.bin':
            old_nav = next(n for n in decode(original)[3] if n[2].get('name') == 'view_navbar')
            gif, old = (next(n for n in p[3] if n[2].get('name') == 'gif_returnplay') for p in (nav, old_nav))
            assert gif[1] == [375 - corner_x(SET0.bar, old[1][3]) - old[1][2], *old[1][1:]]
            assert nav[2].get('visible') != 'false' and nav[2].get('enable') != 'false'
            gif[1][0] = old[1][0]
            assert nav == old_nav, 'only the right button keeps clear of the glass'
        else:
            assert nav[2]['visible'] == 'false' and nav[2]['enable'] == 'false'
        assert not [v for n in walk(root) if n[0] in ('button', 'list_item', 'table_row')
                    for k, v in n[2].items() if k.endswith(':bg_color') and v == '#000000'], 'Opaque inline row background'
        old_nodes, new_nodes = list(walk(decode(original))), list(walk(root))
        assert len(old_nodes) == len(new_nodes)
        for old, node in zip(old_nodes, new_nodes):
            for key, value in old[2].items():
                if short in SETTINGS_SLIDERS and node[0] == 'slider' and key == 'style':
                    value = 's_ipod_progress'
                if 'font' in key or key == 'style': assert node[2][key] == value
        if short in ('folder_page.bin', 'localmusic_page.bin', 'localmusic/localclass_page.bin', 'localmusic/playlist_page.bin'):
            surface = next(n for n in root[3] if n[0] in ('list_view', 'table_view'))
            top = 50 if short == 'localmusic/playlist_page.bin' else 0
            assert surface[1][1:] == [top, 375, BOTTOM-top], 'Lists must fill the client area'
            assert 4*PITCH <= BOTTOM, 'Four complete rows must fit'
        # Corrupt inputs must be rejected, never silently patched.
        try: patch_asset(short, original[:-1]+b'x')
        except ValueError: pass
        else: raise AssertionError('Accepted a changed asset')
    # Every geometry set's built list windows take the row height of the page's pitch
    # immediates (art pages take art_pitch), and its rows fit.
    from theme import builtins, geometry_sets, SCHEMA
    from ipod import PAGE_KIND as page_kind, page_rows
    # Classic's Playlists rows (pl_row) are the theme's page_detail high in a list pitched at song_pitch: one height.
    for t in builtins():
        for g in geometry_sets([t]):
            if not g.toolbar: assert g.song_pitch == t['page_detail'], (t['name'], g.name)
    for g in geometry_sets(builtins()):
        assert g.body <= g.pitch and g.art_body <= g.art_pitch and g.song_body <= g.song_pitch, g.name
        assert g.art + 2*g.art_inset <= g.art_body, g.name
        assert g.text_art + 2*g.text_art_inset <= g.body or not g.text_art, g.name   # text rows' artwork fits, or none
        for y, h, body in ((g.title24_y, 24, g.body), (g.title_y, 20, g.body), (g.meta_y, 16, g.body), (g.count_y, 16, g.body),
                           (g.art_title24_y, 24, g.art_body), (g.art_meta_y, 16, g.art_body),
                           (g.song_title24_y, 24, g.song_body), (g.song_meta_y, 16, g.song_body)):
            assert 0 <= y and y + h <= body, (g.name, y, h, body)                    # every stock row label inside its body
        checked = set()
        for short, kind in page_kind.items():
            folder, _, base = short.rpartition('/')
            mine = ui + (folder and folder + '/') + f'{g.name}_{base}'
            new = decode(read('rootfs.squashfs', mine if 'squashfs-root/' + mine in names else ui + short))
            old = {n[2].get('name'): n[2] for n in walk(decode(read('stock.squashfs', ui + short)))}
            for n in walk(new):
                for prop in ('row_height', 'default_item_height'):
                    if old.get(n[2].get('name'), {}).get(prop) == '78':
                        assert n[2][prop] == str(page_rows(g, kind)[0]), (g.name, short, prop)
                        checked.add(short)
        assert checked == set(page_kind) - {'localmusic/album_page.bin'}, checked  # album_page's grid keeps 160
        # A set without toolbars: Playlists' toolbar hides, stock's widgets alive for its rows' clicks, its list takes the
        # bar's room with rows of their own heights (no item_height forces them); More's rows start at the top.
        if not g.toolbar:
            for short in ('localmusic/playlist_page.bin', 'localmusic/playlistsmore_page.bin'):
                folder, _, base = short.rpartition('/')
                new = decode(read('rootfs.squashfs', ui + f'{folder}/{g.name}_{base}'))
                nav = next(n for n in new[3] if n[2].get('name') == 'view_navbar')
                assert nav[2]['visible'] == 'false' and nav[2]['enable'] == 'false', short
                if short == 'localmusic/playlist_page.bin':
                    surface = next(n for n in new[3] if n[0] == 'list_view')
                    assert surface[1][1] == 0 and surface[2]['default_item_height'] == str(g.song_pitch) and 'item_height' not in surface[2]
                else:
                    assert [n[1][1] for n in new[3] if n[0] == 'list_item'] == [0, g.pitch]
        assert g.set_top + g.set_rows*g.set_row <= 320 - g.bar, g.name
        # Home's rows are the set's and fit; a theme with Home's chevron ends its labels short of the
        # glyph (x 20 of list_into) in both widths, as Classic's below.
        mine = ui + f'{g.name}_{HOME_PAGE}'
        listed = {n[2].get('name'): n for n in walk(decode(read('rootfs.squashfs', mine if 'squashfs-root/' + mine in names else ui + HOME_PAGE)))}['list_view_home']
        assert listed[2]['item_height'] == str(g.home_row) and HOME_TOP + 7*g.home_row <= 320 - g.bar, g.name
        for t in builtins():
            if g in geometry_sets([t]) and t['chevron_home']:
                # a theme's own chevron in Split: the label ends at it
                assert t['home_label_end[0]'] >= (inc('HOME_SPLIT_W') - t['home_chevron_x'] if t['home_chevron_x']
                                                  else inc('CHEVRON_W') - inc('HOME_CHEVRON_SHIFT') - 15), t['id']
                assert t['home_label_end[1]'] >= inc('CHEVRON_W') - inc('HOME_FULL_CHEVRON_SHIFT') - 15, t['id']
        for rel in UI_ASSETS:
            folder, _, base = rel.rpartition('/')
            mine = ui + (folder and folder + '/') + f'{g.name}_{base}'
            if 'squashfs-root/' + mine not in names: continue
            for n in walk(decode(read('rootfs.squashfs', mine))):
                if n[0] != 'list_view' or n[2].get('default_item_height') != str(g.set_row): continue
                if rel in NAVBAR_ONLY:  # settings lists: the set's rows from its top
                    h = 320 - g.bar - g.set_top if g.list_end else g.set_rows*g.set_row
                    assert n[1] == [0, g.set_top, 375, h] and 'item_height' not in n[2], (g.name, rel)
                else:                   # any other list with that row height is not one (settings_list)
                    assert n[2].get('item_height') == str(g.set_row), (g.name, rel)
        if g.text_x:  # text from text_x clears the glass at the first row and at list_end's last; the lists take the window
            assert g.text_x >= corner_x(g.bar + 6, g.pitch - 12) and g.list_end % g.pitch == 0, g.name
            assert corner_x(g.bar + g.list_end - g.pitch + 6, g.pitch - 12) <= g.text_x < corner_x(g.bar + g.list_end + 6, g.pitch - 12), g.name
            ends = {}
            for rel in UI_ASSETS:  # every list box the transform resizes ends at the window's end
                folder, _, base = rel.rpartition('/')
                mine = ui + (folder and folder + '/') + f'{g.name}_{base}'
                if 'squashfs-root/' + mine not in names or rel in NAVBAR_ONLY: continue
                was = {n[2].get('name'): n[1] for n in decode(read('stock.squashfs', ui + rel))[3]}
                for n in decode(read('rootfs.squashfs', mine))[3]:
                    old = was.get(n[2].get('name'))
                    if n[0] in ('list_view', 'table_view') and old and old[1] in (50, 100) and n[1] != old:
                        ends[rel] = n[1][1] + n[1][3]
            assert ends and set(ends.values()) == {320 - g.bar}, (g.name, ends)
        if g.bar_px:  # Classic's bar: one cap centre, the title clear of the glass, the clock centred, no idle mark
            m = status_metrics(g, CLASSIC_LIGHT_FONT_SRC)
            bar = {n[2].get('name'): n for n in walk(decode(read('rootfs.squashfs', ui + f'{g.name}_system_bar.bin')))}
            assert bar['label_title'][1] == m['title'] and bar['label_title'][2]['ellipses'] == 'true' and bar['label_clock'][1] == m['clock'] and 'label_idle' not in bar, g.name
            assert 2 * m['cap_top'] + m['cap'] in (g.bar - 3, g.bar - 2) and m['inset'] >= corner_inset(m['cap_top']), g.name
            assert 2 * m['clock'][0] + m['clock'][2] == 375, g.name
            # the battery's nub ends clear of the glass, at its top row, above the bar's two lines
            xm = g.bar_right
            assert xm >= corner_inset((g.bar - 2 - g.batt_h) // 2) and g.batt_h <= g.bar - 1 and bar['view_right'][2]['children_layout'].endswith(f'xm={xm},s={inc("STATUS_GAP")})'), g.name
            size = SCHEMA['bar.title.font_size'].field
            assert {t[size] for t in builtins() if g in geometry_sets([t])} == {g.bar_px}, g.name  # the theme's bar text is the set's
        if g.np_ipod:  # Classic's Now Playing: its text fits, in status_metrics' model (stb scales ascent - descent to the size)
            face = TTFont(CLASSIC_LIGHT_FONT_SRC, lazy=True)
            cmap = face.getBestCmap()
            ink = lambda text, px: math.ceil(sum(face['hmtx'][cmap[ord(c)]][0] for c in text) * px / (face['hhea'].ascent - face['hhea'].descent))
            page = {n[2].get('name'): n for n in walk(decode(read('rootfs.squashfs', ui + f'{g.name}_{PLAYING_PAGE}')))}
            # the times beside the bar in "-9:59"'s boxes (the build's class, the widest bar) hold their font's line, their outer
            # edges and the bar's ends clear of the glass; so in every length class np_bar.c ipod_times fits them to: each class's longest times, any digit, the outer
            # edges where the build put them, the gap kept, the bar between
            for name in ('label_playtime', 'label_ipod_remain'):
                x, y, w, h = page[name][1]
                assert w == NP_IPOD_TIME_WS[0] and inc('NP_IPOD_TIME_PX') <= h, (g.name, name)
                assert min(x, 375 - x - w) >= corner_x(g.bar + y, h), (g.name, name)
            (ex, ey, _, eh), (sx, sy, _, sh) = page['label_playtime'][1], page['slider_play'][1]
            for tw, longest in zip(NP_IPOD_TIME_WS, ('9:59', '59:59', '9:59:59')):
                bx = ex + tw + inc('NP_IPOD_TIME_GAP')
                for d in '0123456789':
                    assert ink('-' + re.sub(r'\d', d, longest), inc('NP_IPOD_TIME_PX')) <= tw, (g.name, tw, d)
                top = sy + (sh - inc('NP_BAR_IPOD')) // 2
                assert bx - inc('NP_IPOD_TIME_GAP') - tw == ex and bx >= corner_x(g.bar + top, inc('NP_BAR_IPOD') + inc('SCRUB_REFLECT_ROWS')), (g.name, tw)
                assert 375 - 2 * bx < page['slider_play'][1][2] or tw == NP_IPOD_TIME_WS[0], (g.name, tw)
            # the info page's rows (now_playing.c ringnav_np_info): each holds the info role's size, its name fits, the rows end above
            # the dots and both columns clear the glass
            px = {t['font_px[ROLE_INFO]'] for t in builtins() if g in geometry_sets([t])}
            assert len(px) == 1, g.name
            px = px.pop()
            info = page['view_info'][3]
            dy = g.bar + page['slide_view_view'][1][1]
            for key, n in zip((b'album', b'genre', b'player_filesize', b'player_era', b'player_encoding', b'player_bitdepth', b'player_bitrate', b'player_samplerate', b'player_location'), info):
                value = page[n[2]['name'] + '_value']
                assert n[1][3] == value[1][3] >= px and ink(table[key].decode(), px) <= n[1][2] and value[1][0] == n[1][0] + n[1][2], (g.name, table[key])
                assert min(n[1][0], 375 - value[1][0] - value[1][2]) >= corner_x(dy + n[1][1], n[1][3]), (g.name, table[key])
            assert len(info) == 18 and info[8][1][1] + info[8][1][3] <= page['slide_indicator1'][1][1], g.name
    for address in [AUDIT['immediates'][0]['sites'][0][0], '0x53683c', '0x5387f8', '0x4b59e4', AUDIT['row_layout_calls']['sites'][0][0],
                    hex(inc('LIST_VIEW_LAYOUT_SLOT'))]:
        damaged = bytearray(stock)
        damaged[fileoff(stock, int(address, 16))] ^= 1
        try: patch_code(damaged, payload_symbols)
        except ValueError: pass
        else: raise AssertionError(f'Accepted a changed instruction at {address}')
    print('Asset geometry, exclusion parity and mismatch rejection passed.')

if __name__ == '__main__':
    import argparse, json, pathlib, subprocess, tempfile
    from unittest.mock import patch
    from build import build, check, run, sha
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('zip',type=pathlib.Path,nargs='?')
    ap.add_argument('--build', type=pathlib.Path)
    args=ap.parse_args()
    if args.build: validate_assets(args.build)
    if args.zip:
        # Reproducibility and update.tar's MD5s are release.py package's; this covers the logo and quoting.
        with tempfile.TemporaryDirectory(prefix='q2-package-') as tmp:
            root=pathlib.Path(tmp)
            custom=root/"custom ' logo.jpg"
            custom.write_bytes(logo)
            a=root/"build ' a"
            def change_source(*command):
                if command[0]=='mksquashfs':
                    custom.write_bytes(b'edited during compression')
                    (a/'demo').rename(a/'demo.gone')  # a file it can't read stops it, not packed empty
                    try: run(*command)
                    except subprocess.CalledProcessError: pass
                    else: check(False, 'mksquashfs packed a missing demo')
                    (a/'demo.gone').rename(a/'demo')
                return run(*command)
            with patch('build.run',side_effect=change_source):
                build(args.zip,a,custom)
            validate_assets(a)
            manifest=json.loads((a/'manifest.json').read_text())
            assert manifest['logo_sha256']==sha(logo)
            for rel,expected in [('release/assets/default/raw/images/xx/logo.jpg',logo),
                                 ('release/bin/demo',(a/'demo').read_bytes())]:
                assert subprocess.check_output(['unsquashfs','-cat',str(a/'rootfs.squashfs'),rel])==expected
            print('Packaging, mutable logo and quoted paths checks passed.')
