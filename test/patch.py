#!/usr/bin/env python3
"""Execute the actual patched MIPS callback with stock filter and mocked UI services.
Requires unicorn==2.1.4. Does not emulate the entire device or flash hardware.

  python3 test/patch.py BUILD [SCENARIO ...]   # every file of test/scenarios/ below, or those named

Each scenario file runs in a process of its own, Q2_JOBS (4) at a time; Q2_JOBS=1 runs them here, one after another.
"""
import concurrent.futures, gc, os, pathlib, re, runpy, subprocess, sys, tempfile

SCENARIOS = (  # in case order: a trace's `== N` counts on through them. classic_modern runs flat_pages, whose helpers it takes
    'machine_core', 'nav_rows', 'nav_recall', 'nav_confirm', 'nav_wheel', 'pages_menus', 'nav_lists', 'bluetooth',
    'library_scan', 'library', 'artist_albums', 'labels_edit', 'label_detach', 'now_playing', 'scrub_lyrics',
    'ratings_era', 'coverflow', 'coverflow_tags', 'accents', 'settings_pages', 'classic_rows', 'folders',
    'games_streaming', 'card_apps', 'app_store', 'requests_update', 'lock_screen', 'settings_playback', 'settings_rows',
    'power', 'wifi_system', 'source_page', 'headset_np', 'classic_modern', 'rotate', 'raster', 'name_sort',
    'record_sort', 'sample_rate')
DONE = 'MIPS execution scenarios passed; toolkit services mocked, stock lock filter executed.'


def here(names):
    """The scenarios in this process, in turn."""
    import q2emu
    for name in names:
        # An import keeps a completed file's globals (and its Unicorn machines) alive until exit.
        # Run it in a temporary namespace and collect cycles through its callbacks afterwards.
        runpy.run_module('scenarios.' + name)
        gc.collect()
    print(f'{q2emu.checks} {DONE}')


def apart(build, names, jobs):
    """Each scenario in its own process: the output in case order, one count, one Q2_TRACE, and every failure named."""
    trace = os.environ.get('Q2_TRACE')
    with tempfile.TemporaryDirectory() as folder:
        def run(name):
            env = {**os.environ, 'Q2_JOBS': '1'} | ({'Q2_TRACE': f'{folder}/{name}'} if trace else {})
            return subprocess.run([sys.executable, __file__, build, name], env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        total, failed = 1, []  # q2emu's check of its own count is the first case of every process
        with concurrent.futures.ThreadPoolExecutor(jobs) as pool, open(trace or os.devnull, 'w') as merged:
            for name, done in zip(names, pool.map(run, names)):
                count = re.search(rf'^(\d+) {re.escape(DONE)}\n', done.stdout, re.M)
                print(done.stdout.replace(count[0], '') if count else done.stdout, end='', flush=True)
                if done.returncode or not count:
                    failed.append(name)
                    continue
                if trace:
                    merged.write(re.sub(r'^== (\d+)$', lambda m: f'== {int(m[1]) + total - 1}',
                                        pathlib.Path(folder, name).read_text(), flags=re.M))
                total += int(count[1]) - 1
    if failed: sys.exit(f'Failed: {", ".join(failed)} (alone: python3 test/patch.py {build} {failed[0]})')
    print(f'{total} {DONE}')


if __name__ == '__main__':
    build, names = (sys.argv + ['build'])[1], tuple(sys.argv[2:]) or SCENARIOS
    if unknown := set(names) - set(SCENARIOS): sys.exit(f'No such scenario: {", ".join(sorted(unknown))}')
    jobs = int(os.getenv('Q2_JOBS', '4'))
    if jobs == 1 or len(names) == 1: here(names)
    else: apart(build, names, jobs)
