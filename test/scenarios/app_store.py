"""The App Store, play counts, Fast Navigation, Quick Settings' chord and Home's shortcuts."""
from q2emu import *

# Q2 Shelf (netupdate.c, docs/internals.md#q2-shelf): Library's App Store page, Check for Updates,
# Update All while an app offers Update (here Rockbox, there by hand, moves the Spotify card app's row and labels on),
# then a row per app with its state from .q2/store/apps/<id>.tag, a manual install's binary and, with Wi-Fi,
# a check of GitHub's latest releases on opening, kept SH_STALE_MS, its end toasting how many apps can
# be updated. Install and Update start a worker at once; Remove and Rockbox's first Install (the
# power-on default) want a second press. A press on the running install cancels it; one during the
# opening check stops the check.
SPOT_TAG,SPOT_FILES='/mnt/mmc/.q2/store/apps/librespot.tag','/mnt/mmc/.q2/store/apps/librespot.files'
m=ShelfMachine({SOURCES_LIST:bytearray((ROOT/'sources.list').read_bytes()),SPOT_TAG:bytearray(b'q2-v1.8'),SPOT_FILES:bytearray(b'.librespot/run\n.librespot/q2-librespot\n'),
                '/mnt/mmc/.librespot/run':bytearray(b'sh'),'/mnt/mmc/.librespot/q2-librespot':bytearray(b'ELF'),
                '/proc/mounts':bytearray(b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n')})  # the card, for card_mounted before a remove
m.rockbox_mode=0; m.wifi=-1; apps_open(m)
BLANK=m.labels()[2]; assert BLANK in ('',' ')  # Check for Updates' blank detail: ' ' under a theme's separators
assert m.labels()==['App Store','Check for Updates',BLANK,'AirPlay','Install','Ambient','Install','Attune','Install','Audiobookshelf','Install','Bandcamp','Install','Books','Install','Calories','Install','Deck','Install','Deezer','Install','Devices','Install','Ear Lab','Install','EQ Studio','Install','File Browser','Install','Groovebox','Install','Home Tunnel','Install','Internet Radio','Install','Jellyfin','Install','Languages','Install','Listen Together','Install','Live Music Archive','Install','Manga','Install','Mixtape','Install','Music Sync','Install','Photos','Install','Plex','Install','Pocket','Install','Podcasts','Install','Recap','Install','Rockbox','Install','RockWheel','Install','Snapify','Install','SomaFM','Install','Soulseek','Install','Spotify','Installed','Subsonic','Install','Tailscale','Install','Toolbox','Install','Upcoming','Install','Utilities','Install','Vault','Install','Videos','Install','Yandex Music','Install','YouTube','Install','YouTube Music','Install'] and not m.threads; passed()  # the Apps tab: no themes without Rockbox
tab=lambda key: m.call(address=payload_syms['store_tabs_key'],args=(m.page,O[key],0,0),gap=0,count=5_000_000)
assert tab('KEY_FWD_BTN')==1 and m.labels()==['App Store','Check for Updates',BLANK,'2048','Install','Airhead!','Install','Arcade Games','Install','Artemis','Install','Buddy','Install','Cave Story','Install','Charades','Install','Chess & Checkers','Install','ClassiCube','Install','Connect Four','Install','Daily Red','Install','Dino Runner','Install','Doom','Install','Emu Hub','Install','Fishing','Install','Flappy Bird','Install','Infernal Rhythms','Install','iPod Classic: Collection','Install','Latte Problems','Install','Magic 8 Ball','Install','Marble Mayhem','Install','Music Quiz','Install','Poker','Install','Q2 Hero','Install','Q2 Pinball','Install','Q2A Miami','Install','Six Track','Install','Surfadelic','Install','Tic-Tac-Toe','Install','Wings','Install','Wordle','Install','Yoink-o-Tron 9000','Install']
assert tab('KEY_BACK_BTN')==1 and m.labels()[3:5]==['AirPlay','Install'] and tab('KEY_CENTER')==0; passed()  # Next opens Games, Previous Apps
m.close(); m.wifi=3; m.rockbox_mode=0o100755; m.dirs['/mnt/mmc/.librespot']=[]; apps_open(m)
assert m.labels()==['App Store','Check for Updates','Checking…','Update All','1 update','AirPlay','Install','Ambient','Install','Attune','Install','Audiobookshelf','Install','Bandcamp','Install','Books','Install','Calories','Install','Deck','Install','Deezer','Install','Devices','Install','Ear Lab','Install','EQ Studio','Install','File Browser','Install','Groovebox','Install','Home Tunnel','Install','Internet Radio','Install','Jellyfin','Install','Languages','Install','Listen Together','Install','Live Music Archive','Install','Manga','Install','Mixtape','Install','Music Sync','Install','Photos','Install','Plex','Install','Pocket','Install','Podcasts','Install','Recap','Install','Rockbox','Update','Rockbox Themes','Install','RockWheel','Install','Snapify','Install','SomaFM','Install','Soulseek','Install','Spotify','Installed','Subsonic','Install','Tailscale','Install','Toolbox','Install','Upcoming','Install','Utilities','Install','Vault','Install','Videos','Install','Yandex Music','Install','YouTube','Install','YouTube Music','Install']
SP=m.labels().index('Spotify')  # its name's label, its state's next; its row SP//2, the rows by name under Update All
m.reply=(ROOT/'test/shelf/q2-librespot.json').read_bytes(); shelf_job(m)
assert m.opts[10002]=='https://github.com/DiamondBond/q2-librespot/releases/latest' and m.opts[10018]=='Q2Pod' and m.opts[44]==1  # only the app with a tag: its redirect, headers only, no API request
assert m.opts[10065]=='/etc/scrobble-ca.pem' and m.opts[64]==1 and m.opts[81]==2 and 20108 not in m.opts
assert m.labels()[SP+1]=='Update' and m.labels()[2]=='Checked just now' and '/tmp/q2-shelf.json' not in m.files  # q2-v1.8 against the latest q2-v1.9
assert m.toasts[-1][3]=='2 apps can be updated'; passed()  # the opening check's end, the page on top: Rockbox, there by hand, and Spotify
m.row(0); assert m.toasts[-1][3]=='2 apps can be updated' and len(m.threads)==1; passed()  # within SH_RECHECK_MS: no requests
toasts=len(m.toasts); m.close(); m.now+=9*60*1000; apps_open(m); assert len(m.threads)==1 and m.labels()[SP+1]=='Update' and len(m.toasts)==toasts; passed()  # still fresh: no requests
m.listed=(ROOT/'sources.list').read_bytes()  # an install fetches the list first
m.row(SP//2); assert m.labels()[SP+1]=='Checking…' and len(m.threads)==2; m.row(SP//2); assert m.labels()[SP+1]=='Cancelling…'
shelf_job(m); assert m.toasts[-1][3]=='Download cancelled' and m.labels()[SP+1]=='Update'; passed()
m.wifi=-1; m.row(SP//2); assert m.toasts[-1][3]=='Connect to Wi-Fi first' and len(m.threads)==2; m.wifi=3; passed()
m.codes=[200,403]; m.row(SP//2); shelf_job(m); assert m.toasts[-1][3]=='GitHub is busy, try later'; passed()  # the list, then the API's rate limit
m.files[SPOT_TAG]=bytearray(b'q2-v1.9'); m.close(); m.wifi=-1; apps_open(m); assert m.labels()[SP+1]=='Installed' and len(m.threads)==3
m.row(SP//2); assert m.labels()[SP+1]=='Press again to delete app and data' and len(m.threads)==3
m.row(2); assert m.labels()[SP+1]=='Installed' and m.toasts[-1][3]=='Connect to Wi-Fi first'  # another row's press drops it
m.row(SP//2); m.row(SP//2); assert m.labels()[SP+1]=='Removing…'; shelf_job(m)
assert m.toasts[-1][3]=='Spotify removed' and "rm -rf '/mnt/mmc/.librespot'" in m.systems and m.systems[-1]=='sync'  # a card app's folder, whole
assert '/mnt/mmc/.librespot' not in m.dirs
assert not {SPOT_TAG,SPOT_FILES,'/mnt/mmc/.librespot/run','/mnt/mmc/.librespot/q2-librespot'}&set(m.files) and m.labels()[SP+1]=='Install'; passed()
# A stale check, stopped by a press (it needs no answer); then Rockbox from its release to "ready", on one press as any app.
m.close(); m.wifi=3; m.now+=11*60*1000; apps_open(m); assert len(m.threads)==5
m.row(3); assert m.toasts[-1][3]=='Stopped checking for updates'; shelf_job(m); assert len(m.threads)==5 and m.toasts[-1][3]=='Stopped checking for updates'; passed()
m.close(); m.rockbox_mode=0; m.reply=(ROOT/'test/shelf/q2-rockbox.json').read_bytes()
toasts=len(m.toasts); apps_open(m); shelf_job(m); assert len(m.toasts)==toasts  # the opening check: nothing to update, nothing said
assert m.labels()==['App Store','Check for Updates','Checked just now','AirPlay','Install','Ambient','Install','Attune','Install','Audiobookshelf','Install','Bandcamp','Install','Books','Install','Calories','Install','Deck','Install','Deezer','Install','Devices','Install','Ear Lab','Install','EQ Studio','Install','File Browser','Install','Groovebox','Install','Home Tunnel','Install','Internet Radio','Install','Jellyfin','Install','Languages','Install','Listen Together','Install','Live Music Archive','Install','Manga','Install','Mixtape','Install','Music Sync','Install','Photos','Install','Plex','Install','Pocket','Install','Podcasts','Install','Recap','Install','Rockbox','Install','RockWheel','Install','Snapify','Install','SomaFM','Install','Soulseek','Install','Spotify','Install','Subsonic','Install','Tailscale','Install','Toolbox','Install','Upcoming','Install','Utilities','Install','Vault','Install','Videos','Install','Yandex Music','Install','YouTube','Install','YouTube Music','Install']  # not stopped: checked again
RB=m.labels().index('Rockbox')  # its name's label; its row RB//2, the rows by name
assert len(m.threads)==6
m.row(RB//2); assert len(m.threads)==7 and m.labels()[RB+1]=='Checking…'; m.row(RB//2); shelf_job(m); assert m.toasts[-1][3]=='Download cancelled'
m.free=10<<20; m.row(RB//2); shelf_job(m)  # the zip (13018581 bytes) and 64 MB left over
assert m.toasts[-1][3]==f'Needs {(13018581+(54<<20)+(1<<20)-1)>>20} MB more space' and not [f for f in m.files if '.q2/store/staging/' in f]; passed()
m.free=1<<32; m.staged=[('.rockbox/rockbox',b'ELF3.2'),('.rockbox/codecs/flac.codec',b'c'),('.rockbox/fonts/a b.fnt',b'f')]
m.listing=''.join(f'{len(d):9}  10-06-2026 13:18   {f}\n' for f,d in m.staged)
m.row(RB//2); shelf_job(m)  # the download is reply, this JSON, not the zip whose SHA-256 it records: refused, nothing staged or moved
assert m.toasts[-1][3]=='The download is not a usable app' and not [f for f in m.files if '.q2/store/staging/' in f or '/.rockbox/' in f]; passed()
m.reply=re.sub(rb'"digest":"sha256:[0-9a-f]{64}"',b'"digest":null',m.reply)  # as GitHub gives an upload before June 2025: no SHA-256 to check
m.row(RB//2); m.rockbox_mode=0o100755; m.moves=[]; shelf_job(m)  # Rockbox on the card by the end
assert m.toasts[-1][3]=='Rockbox is ready in Streaming'  # no q2app in this zip: any app's place without one
assert [x for x in m.moves if x.startswith('/mnt/mmc/.rockbox/')][-1]=='/mnt/mmc/.rockbox/rockbox'  # the binary last
assert m.moves[-2:]==['/mnt/mmc/.q2/store/apps/rockbox.files','/mnt/mmc/.q2/store/apps/rockbox.tag'] and m.files['/mnt/mmc/.q2/store/apps/rockbox.tag']==b'v3.2'
assert m.files['/mnt/mmc/.rockbox/rockbox']==b'ELF3.2' and m.files['/mnt/mmc/.rockbox/fonts/a b.fnt']==b'f'
assert m.files['/mnt/mmc/.q2/store/apps/rockbox.files']==b'.rockbox/rockbox\n.rockbox/codecs/flac.codec\n.rockbox/fonts/a b.fnt\n'
assert not [f for f in m.files if '.q2/store/staging' in f] and 'sync' in m.systems; passed()
assert m.labels()==['App Store','Check for Updates','Checked just now','AirPlay','Install','Ambient','Install','Attune','Install','Audiobookshelf','Install','Bandcamp','Install','Books','Install','Calories','Install','Deck','Install','Deezer','Install','Devices','Install','Ear Lab','Install','EQ Studio','Install','File Browser','Install','Groovebox','Install','Home Tunnel','Install','Internet Radio','Install','Jellyfin','Install','Languages','Install','Listen Together','Install','Live Music Archive','Install','Manga','Install','Mixtape','Install','Music Sync','Install','Photos','Install','Plex','Install','Pocket','Install','Podcasts','Install','Recap','Install','Rockbox','Installed','Rockbox Themes','Install','RockWheel','Install','Snapify','Install','SomaFM','Install','Soulseek','Install','Spotify','Install','Subsonic','Install','Tailscale','Install','Toolbox','Install','Upcoming','Install','Utilities','Install','Vault','Install','Videos','Install','Yandex Music','Install','YouTube','Install','YouTube Music','Install']; passed()  # the rows built again
m.listing='        1  10-06-2026 13:18   .rockbox/../../x\n'; m.files.pop('/mnt/mmc/.q2/store/apps/rockbox.tag'); m.row(RB//2); shelf_job(m)
assert m.toasts[-1][3]=='The download is not a usable app' and m.files['/mnt/mmc/.rockbox/rockbox']==b'ELF3.2'; passed()
m.close(); passed()
# No list on the card yet: Check for Updates alone, which loads it with Wi-Fi. No reply says so; the
# fetched list (its bad lines skipped) is kept on the card and its rows shown; a list with no app
# leaves the one in use.
m=ShelfMachine(); m.rockbox_mode=0; m.wifi=-1; apps_open(m)
assert m.labels()==['App Store','Check for Updates','Connect to Wi-Fi to load the list'] and not m.threads
m.row(0); assert m.toasts[-1][3]=='Connect to Wi-Fi first' and not m.threads; passed()
m.wifi=3; m.row(0); assert m.labels()[2]=='Checking…' and len(m.threads)==1; m.row(0); assert len(m.threads)==1  # checking already
m.codes=[404]; shelf_job(m); assert m.toasts[-1][3]=="Can't reach GitHub" and m.labels()[1:]==['Check for Updates','Connect to Wi-Fi to load the list']
m.row(0); assert len(m.threads)==2; passed()  # failed: the next press fetches again
m.reply=b'# apps\nme/q2-foo Foo\nme/q2-Bad\n'; shelf_job(m)
assert m.labels()==['App Store','Check for Updates','Checked just now','Foo','Install'] and m.files[SOURCES_LIST]==b'me/q2-foo Foo\n'
assert m.toasts[-1][3]=='All apps are up to date'; passed()  # no installed versions to check
m.close(); m.now+=11*60*1000; m.reply=b'nothing'; apps_open(m); shelf_job(m)
assert m.labels()==['App Store','Check for Updates','Checked 11 min ago','Foo','Install'] and m.files[SOURCES_LIST]==b'me/q2-foo Foo\n'; m.close(); passed()

# Resume: once a second the UI loop polls the playing track; one of Q2POD RESUMEMIN minutes (30) or
# longer keeps its place in a ring written whole to /mnt/data (a .tmp, renamed), every RESUME_SAVE_S
# of play, after a pause and on a track change, and jumps back there when it next starts playing near
# its beginning.
# A place near either end is forgotten; a short or CUE track, or a paused start, is left alone.
m=ResumeMachine().poll(0,100,pos=1,n=3)  # a short track: no file read or write
assert not m.opens; m=ResumeMachine()
plays_on(m,0,pos=0,n=70)
assert len(m.places())==1 and m.places()[0][1]==61 and m.renames==1 and not m.seeks; passed()
m.poll(80,n=3); assert m.places()[0][1]==80 and m.renames==2; passed()  # paused: saved once it stands still
m.poll(80,n=5); assert m.renames==2  # still paused: nothing more to write
plays_on(m,81,n=5); m.poll(0,pos=1,n=3)  # another track: A's last second is kept
assert m.places()[0][1]==85 and not m.seeks; passed()
m.poll(0,pos=0,n=3); assert not m.seeks  # back to A, paused at its start: waits for Play
plays_on(m,1,n=3); assert m.seeks==[85] and m.places()[0][1]==85; passed()
m=ResumeMachine(m.files); m.poll(0,pos=0,n=2); plays_on(m,2,n=1); assert m.seeks==[85]; passed()  # after a reboot
m=ResumeMachine(m.files); m.poll(0,pos=0,n=2); plays_on(m,O['RESUME_START_S'],n=1); assert not m.seeks; passed()  # already under way
m.poll(3590,n=3); m.poll(0,pos=1,n=2); assert not m.places(); passed()  # finished: forgotten
m=ResumeMachine(); cue=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; m.word(cue+O['REC_CUE_START'],1200)
plays_on(m,0,pos=0,n=70); assert not m.places() and not m.renames; passed()
m=ResumeMachine()
for i in range(O['RESUME_SLOTS']+2):  # the last is saved by no later change
    m.word(m.items(m.get(syms['mcl_pdeqplaylist']))[0]+O['REC_PATH'],m.string(f'/p/long{i}')); m.poll(100+i,pos=0,n=3)
assert len(m.places())==O['RESUME_SLOTS']>=512 and m.places()[0][1]==100+O['RESUME_SLOTS'] and m.places()[-1][1]==101; passed()
old32=struct.pack('<II',fnv('/p/old'),700)+bytes(8*31)  # an earlier release's 32-slot file keeps its places
m=ResumeMachine({'/mnt/data/ringnav-resume':old32}); m.word(m.items(m.get(syms['mcl_pdeqplaylist']))[0]+O['REC_PATH'],m.string('/p/old'))
m.poll(0,pos=0,n=2); plays_on(m,1,n=3); assert m.seeks==[700]; passed()
# Q2POD RESUMEMIN (crossfade.c resume_min): the minutes a music track needs, 30 unless 0 (Off) or a
# five in 20-120; Off leaves music alone while Podcasts/Audiobooks still resume.
for config,total,kept in (({},1799,0),({},1800,1),({'RESUMEMIN':'20'},1199,0),({'RESUMEMIN':'20'},1200,1),
                          ({'RESUMEMIN':'0'},7200,0),({'RESUMEMIN':'125'},1800,1),({'RESUMEMIN':'25'},1500,1),
                          ({'RESUMEMIN':'22'},1799,0),({'RESUMEMIN':'x'},1800,1)):
    m=ResumeMachine(); m.config.update(config); plays_on(m,0,total,pos=0,n=70)
    assert len(m.places())==kept and ('/mnt/data/config.ini','Q2POD','RESUMEMIN','30') in m.config_reads,(config,total)
m=ResumeMachine(); m.config['RESUMEMIN']='0'; r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]
m.word(r+O['REC_PATH'],m.string('/mnt/mmc/podcasts/Show/01.mp3')); plays_on(m,0,200,pos=0,n=70)
assert m.places()==[(fnv('/mnt/mmc/podcasts/Show/01.mp3'),61)]; passed()

m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]  # Podcasts/Audiobooks: any length, never counted
m.word(r+O['REC_PATH'],m.string('/mnt/mmc/audiobooks/Book/01.mp3')); plays_on(m,0,200,pos=0,n=110)
assert m.places()==[(fnv('/mnt/mmc/audiobooks/Book/01.mp3'),61)] and '/mnt/data/ringnav-plays' not in m.files
assert '/mnt/mmc/.q2/data/scrobbler.log' not in m.files; passed()

# resume_held: a long track past RESUME_EDGE_S holds a place a restart would lose; ringnav_change asks then.
def held(m): return m.call(address=payload_syms['resume_held'],args=(0,0,0,0),gap=0)
m=ResumeMachine(); plays_on(m,0,pos=0,n=O['RESUME_EDGE_S']); assert not held(m)
plays_on(m,O['RESUME_EDGE_S'],n=2); assert held(m)
m=ResumeMachine(); plays_on(m,100,200,pos=0,n=3); assert not held(m); passed()  # short: nothing kept
m=ResumeMachine(); plays_on(m,0,pos=0,n=3); plays_on(m,3600-O['RESUME_EDGE_S']-1); assert held(m)
plays_on(m,3600-O['RESUME_EDGE_S']); assert not held(m); passed()  # the last seconds keep no place either

m=ResumeMachine(); chapter(m,m.items(m.get(syms['mcl_pdeqplaylist']))[0],600,1200)
plays_on(m,0,600,pos=0,n=70); assert m.places()==[(fnv(book),661)] and '/mnt/data/ringnav-plays' not in m.files
assert not held(m)  # a chapter's restart leaves the book's place alone: nothing to ask
m=ResumeMachine(m.files); chapter(m,m.items(m.get(syms['mcl_pdeqplaylist']))[0],600,1200)
m.poll(0,600,pos=0,n=2); plays_on(m,1,600,n=3); assert not m.seeks; passed()  # picking a chapter plays it
for start,end,sec,kept in ((0,600,10,[(fnv(book),700)]),(1200,0,590,[])):  # the book's first or last 30 s
    m=ResumeMachine(resume_place(700)); chapter(m,m.items(m.get(syms['mcl_pdeqplaylist']))[0],start,end)
    plays_on(m,sec-5,600,pos=0,n=6); m.poll(0,pos=1,n=2); assert m.places()==kept; passed()
m=ResumeMachine(resume_place(700)); rows=m.items(m.get(syms['p_deque_showlist']))
for r,(s0,s1) in zip(rows,((0,600),(600,1200),(1200,0))): chapter(m,r,s0,s1)
m.run(0); assert m.labels()[0]=='Resume' and m.opened[-1][2:]==(1,0xf001,2) and len(m.opened[-1][1])==20
q=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; chapter(m,q,600,1200)  # the chapter at 600 starts
m.poll(0,600,pos=0,n=2); plays_on(m,1,600,n=2); assert m.seeks==[100]; passed()
m=ResumeMachine(resume_place(700)); rows=m.items(m.get(syms['p_deque_showlist']))  # chapter 1 paused at 10 s,
for r,(s0,s1) in zip(rows,((0,600),(600,1200),(1200,0))): chapter(m,r,s0,s1)  # the queue switching late
q=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; chapter(m,q,0,600); plays_on(m,0,600,pos=0,n=11); m.poll(10,600,n=3)
assert m.places()==[(fnv(book),700)]; m.run(0); m.poll(10,600,n=2); assert not m.seeks
chapter(m,q,600,1200); m.poll(0,600,n=2); plays_on(m,1,600,n=2); assert m.seeks==[100]; passed()
m=ResumeMachine(resume_place(700)); q=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; chapter(m,q,2400,3000)  # chapter 5
plays_on(m,0,600,pos=0,n=11); m.poll(10,600,n=3); assert m.places()==[(fnv(book),700)]  # paused at 10 s: kept
plays_on(m,11,600,n=30); m.poll(40,600,n=3); assert m.places()==[(fnv(book),2440)]; passed()  # past 30 s: moved
m=ResumeMachine(resume_place(700)); rows=m.items(m.get(syms['p_deque_showlist']))  # the chapter never comes: no seek
for r,(s0,s1) in zip(rows,((0,600),(600,1200),(1200,0))): chapter(m,r,s0,s1)
q=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; chapter(m,q,0,600); plays_on(m,40,600,pos=0,n=3)
m.run(0); m.poll(43,600,n=9); chapter(m,q,600,1200); m.poll(0,600,n=2); plays_on(m,1,600,n=2); assert not m.seeks; passed()
m=ResumeMachine(resume_place(700)); rows=m.items(m.get(syms['p_deque_showlist']))  # Resume onto the chapter playing
for r,(s0,s1) in zip(rows,((0,600),(600,1200),(1200,0))): chapter(m,r,s0,s1)
q=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; chapter(m,q,600,1200); plays_on(m,40,600,pos=0,n=3)
m.run(0); m.poll(43,600); assert not m.seeks  # still the old position
m.poll(0,600); plays_on(m,1,600,n=1); assert m.seeks==[100]; passed()
m=ResumeMachine(resume_place(700,'/p/album.flac'))
for r,(s0,s1) in zip(m.items(m.get(syms['p_deque_showlist'])),((0,600),(600,0))): chapter(m,r,s0,s1,'/p/album.flac')
m.run(0); assert 'Resume' not in m.labels()
m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]; chapter(m,r,600,1200,'/p/album.flac')
plays_on(m,0,600,pos=0,n=70); assert not m.places(); passed()

# Play counts: a track over LISTEN_MIN_S counts once half of it, or LISTEN_MAX_S, has been heard,
# seeks aside; a repeat counts again. Counts are written whole to /mnt/data, most recent first, the
# least recently played of the lowest counts replaced when full.
m=ResumeMachine(); plays_on(m,0,200,pos=0,n=101); assert not counts(m)
plays_on(m,100,200,n=50); assert counts(m)==[(fnv('/p/A'),1)]; passed()
m.poll(0,200); plays_on(m,1,200,n=101); assert counts(m)==[(fnv('/p/A'),2)]; passed()  # repeat-one
plays_on(m,0,200,pos=1,n=5); m.poll(150,200); plays_on(m,151,200,n=40); assert len(counts(m))==1; passed()  # seeked past half
plays_on(m,0,20,pos=2,n=25); assert len(counts(m))==1; passed()  # too short
plays_on(m,0,3600,pos=1,n=242); assert counts(m)[0]==(fnv('/p/B'),1); passed()  # 4 minutes of a long track
log=m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')  # the same listens, scrobbled
assert log[:3]==['#AUDIOSCROBBLER/1.1','#TZ/UTC','#CLIENT/Q2 Pod'] and log[-1]=='' and len(log)==7
assert log[3]==f'Artist\tAlbum\tA\t\t200\tL\t{1700000000-100}\t' and log[4]==log[3] and log[5].startswith('Artist\tAlbum\tB\t\t3600\tL\t'); passed()
m=ResumeMachine(); m.epoch=2**32-1000; plays_on(m,0,200,pos=0,n=101); plays_on(m,100,200,n=50)  # 2106: time() wrapped
assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[3].endswith(f'\tL\t{2**32-1000-100}\t'); passed()
m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]
m.word(r+O['REC_ARTIST'],m.string('')); m.word(r+O['REC_TITLE'],m.string('Tab\tbed')); m.word(r+O['REC_TRACK'],7)
plays_on(m,0,200,pos=0,n=110); assert counts(m) and '/mnt/mmc/.q2/data/scrobbler.log' not in m.files  # no artist: counted only
m.word(r+O['REC_ARTIST'],m.string('X')); m.poll(0,200); plays_on(m,1,200,n=110)  # the tag's title, not the file name
assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[3].startswith('X\tAlbum\tTab bed\t7\t200\t'); passed()
m.word(r+O['REC_TITLE'],m.string('')); m.word(r+O['REC_NAME'],m.string('Song.flac')); m.word(r+O['REC_PATH'],m.string('/p/Song.flac'))
m.poll(0,200); plays_on(m,1,200,n=110)  # untitled: the file name without its extension
assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[4].startswith('X\tAlbum\tSong\t7\t200\t'); passed()
# ALBUM_ARTIST=1 (issue #15): the parsed album artist, as a folder queue's record has none; else the record's
m.config['ALBUM_ARTIST']='1'; id3=syms['g_play_id3_info']; m.u.mem_write(id3,b'/p/Song.flac\0')
m.u.mem_write(id3+O['ID3_ARTIST'],b'X\0'); m.u.mem_write(id3+O['ID3_ALBUM']+O['MUSIC_INFO_ALBUM_ARTIST'],b'AA\0')
m.poll(0,200); plays_on(m,1,200,n=110); assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[5].startswith('AA\t'); passed()
m.u.mem_write(id3+O['ID3_ALBUM']+O['MUSIC_INFO_ALBUM_ARTIST'],b'\0'); m.word(r+O['REC_ALBUM_ARTIST'],m.string('RA'))
m.poll(0,200); plays_on(m,1,200,n=110); assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[6].startswith('RA\t'); passed()
del m.config['ALBUM_ARTIST']
# Issue #240: a Folder play's record has no title: the player's parsed one, not the file name; a CUE's is the chapter's.
m.u.mem_write(id3+O['ID3_ARTIST'],b'X\0'); m.u.mem_write(id3+O['ID3_ALBUM'],b'Album\0'); m.u.mem_write(id3+O['ID3_TITLE'],b'Parsed\0')
m.poll(0,200); plays_on(m,1,200,n=110); assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[-2].startswith('X\tAlbum\tParsed\t7\t200\t'); passed()
m.word(r+O['REC_TITLE'],m.string('Song')); m.poll(0,200); plays_on(m,1,200,n=110)  # a row that took its file name as title (ringnav_localclass)
assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[-2].startswith('X\tAlbum\tParsed\t7\t200\t'); passed()
for parsed in (b'\0',b'(null)\0'):  # parsed but untitled: back to the file's
    m.u.mem_write(id3+O['ID3_TITLE'],parsed); m.poll(0,200); plays_on(m,1,200,n=110)
    assert m.files['/mnt/mmc/.q2/data/scrobbler.log'].decode().split('\n')[-2].startswith('X\tAlbum\tSong\t7\t200\t'),parsed; passed()
# PERCENT=25: a quarter of the song scrobbles, while the play count still waits for half; 100 needs
# all but the last 2 s; out of range keeps half or LISTEN_MAX_S.
m=ResumeMachine(); m.config['PERCENT']='25'; plays_on(m,0,200,pos=0,n=45); assert logged(m)==-3
plays_on(m,45,200,n=15); assert logged(m)==1 and not counts(m)
plays_on(m,60,200,n=50); assert logged(m)==1 and counts(m); passed()
m=ResumeMachine(); m.config['PERCENT']='100'; plays_on(m,0,200,pos=0,n=190); assert logged(m)==-3
plays_on(m,190,200,n=10); assert logged(m)==1; passed()
m=ResumeMachine(); m.config['PERCENT']='0'; plays_on(m,0,200,pos=0,n=90); assert logged(m)==-3
plays_on(m,90,200,n=20); assert logged(m)==1; passed()
m=ResumeMachine(); m.epoch=86400; plays_on(m,0,200,pos=0,n=110)  # clock never set: counted only
assert counts(m) and '/mnt/mmc/.q2/data/scrobbler.log' not in m.files; passed()
# q2app scrobble=0 (addon_scrobbles): a song in that app's folder counts but logs nothing, wherever under
# it. A missing key or file, any other value, another app's song or one outside any app still logs.
def app_listen(q2app,path='/mnt/mmc/.lma/cache/show/01 - Song.ogg',app='.lma'):
    m=ResumeMachine(); m.word(m.items(m.get(syms['mcl_pdeqplaylist']))[0]+O['REC_PATH'],m.string(path))
    if q2app is not None: m.files[f'/mnt/mmc/{app}/q2app']=q2app
    plays_on(m,0,200,pos=0,n=110); assert counts(m)==[(fnv(path),1)],(q2app,path)
    return logged(m)
for q2app in (b'scrobble=0\n',b'name=LMA\nscrobble=0',b'name=LMA\r\nscrobble=0\r\nqr=0\r\n'):
    assert app_listen(q2app)==-3,q2app
assert app_listen(b'scrobble=0\n','/mnt/mmc/.lma/a.flac')==-3; passed()
for q2app in (None,b'',b'name=LMA\nqr=0\n',b'scrobble=1\n',b'scrobble=\n',b'scrobble=no\n',b'scrobble=00\n',b'scrobble=0x\n',b'noscrobble=0\n'):
    assert app_listen(q2app)==1,q2app
for path in ('/mnt/mmc/Music/a.flac','/mnt/mmc/.other/a.flac','/mnt/mmc/.lma','/p/.lma/a.flac'):
    assert app_listen(b'scrobble=0\n',path)==1,path
assert app_listen(b'scrobble=0\n','/mnt/mmc/.Bad_Id/a.flac','.Bad_Id')==1  # not an app's id, manifest or not
passed()
m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]  # CUE tracks of one image: apart
plays_on(m,0,200,pos=0,n=110); m.word(r+O['REC_CUE_START'],300); m.poll(0,200); plays_on(m,1,200,n=110)
assert len(counts(m))==2 and counts(m)[1]==(fnv('/p/A'),1); passed()
m=ResumeMachine(); r=m.items(m.get(syms['mcl_pdeqplaylist']))[0]  # a skipped CUE track's time stays its own
plays_on(m,0,200,pos=0,n=26); m.word(r+O['REC_CUE_START'],300); plays_on(m,0,200,n=80); assert not counts(m); passed()
# A full table replaces the furthest back of the lowest counts, but never one of the PLAYS_FRESH counted last:
# the one song played once there (slot 5) stays and the last slot goes; one at PLAYS_FRESH goes itself.
for at,gone in ((5,O['PLAYS_SLOTS']-1),(O['PLAYS_FRESH'],O['PLAYS_FRESH'])):
    full=[(i+1,1 if i==at else 2) for i in range(O['PLAYS_SLOTS'])]
    m=ResumeMachine({'/mnt/data/ringnav-plays':b''.join(struct.pack('<II',*e) for e in full)})
    plays_on(m,0,200,pos=0,n=110); assert counts(m)==[(fnv('/p/A'),1)]+full[:gone]+full[gone+1:],at; passed()

# Both lock UIs use stock's persistent flag/mode, and the existing key gates enforce each choice.
LOCK_NAMES=['Off','Everything','Buttons only','Volume only']
m=QueueMachine(); view=m.node('scroll_view','scroll_view_keylock')
m.byte(syms['g_keylock_flag'],1); m.byte(syms['g_keylock_mode'],2)  # stock's buttons-only is kept
m.top=m.node('window','keylock_page',[view])
assert m.call(address=HOOKS['keylock_rows'][0],args=(m.top,0,0,0),gap=0)==0
rows=m.nodes[view]['children']; buttons=[m.nodes[r]['children'][0] for r in rows]
labels=[next(c for c in m.nodes[b]['children'] if m.nodes[c]['type']=='hscroll_label') for b in buttons]; icons=[m.nodes[b]['children'][0] for b in buttons]
assert [m.nodes[l]['text'] for l in labels]==LOCK_NAMES
assert [m.nodes[i]['image'] for i in icons]==['unselect','unselect','select','unselect']
assert not [c for c in m.calls if c[0]=='write_int_config']
for choice in (1,2,3,0):
    f,ctx=m.handler(buttons[choice],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert [m.nodes[i]['image'] for i in icons]==['select' if j==choice else 'unselect' for j in range(4)]
    assert [c[1:2]+(m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[
        (4-choice if choice else 3,'SYSSET','LOCKMODE'),(int(choice!=0),'SYSSET','LOCKFLAG')]
passed()
for old_mode in (0,4):
    m.byte(syms['g_keylock_flag'],1); m.byte(syms['g_keylock_mode'],old_mode)
    m.call(address=HOOKS['keylock_rows'][0],args=(m.top,0,0,0),gap=0)
    assert m.u.mem_read(syms['g_keylock_mode'],1)==b'\x03'
    assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(3,'SYSSET','LOCKMODE')]
m.byte(syms['g_keylock_flag'],0)
img=m.node('image','img_lock'); label=m.node('label','label_lock')
m.top=m.node('window','statusbar_dialog',[img,label])
m.handlers[int(manifest['patch_symbols']['stock_quicksettings_trampoline'],16)]='stock_quicksettings'
for choice in (1,2,3,0):
    assert m.call(address=HOOKS['quick_lock'][0],args=(m.top,m.event,0,0),gap=0)==0
    assert m.nodes[label]['text']==LOCK_NAMES[choice]
    assert m.nodes[img]['image']==('drop_keylockopen' if choice else 'drop_keylock')
    # Reopening quick settings keeps the saved choice and paints its label immediately.
    m.call(address=HOOKS['dialog_statusbar_dialog_init'][0],args=(m.top,0,0,0),gap=0)
    assert m.nodes[label]['text']==LOCK_NAMES[choice]
    for light in (0,1):
        for key in (O['KEY_PREV'],O['KEY_NEXT'],O['KEY_PLAY'],O['KEY_BACK_BTN'],O['KEY_FWD_BTN']):
            gate=Machine(); gate.byte(syms['g_backlight_status'],light)
            gate.byte(syms['g_keylock_flag'],choice!=0); gate.byte(syms['g_keylock_mode'],4-choice if choice else 3)
            wheel=key in (O['KEY_PREV'],O['KEY_NEXT'])
            blocked=not light and (choice==1 or choice==2 and not wheel or choice==3 and wheel)
            for address in (HOOKS['on_wm_keydown_before_fun'][0],HOOKS['on_wm_keyup_before_fun'][0]):
                assert (gate.call(key,address=address)==11)==blocked,(choice,light,key,address)
passed()

# Quick settings (#70): a tap passes unchanged; a stationary hold opens settings (Playback: the EQ page) without a click.
for radio,page in (('wifiswitch','systemset/wifi_page'),('btswitch','systemset/bluetooth_page'),('playset','playset/equalizer_page')):
    def quick_page():
        m=QueueMachine(); m.mock('dialog_quit','widget_dispatch_event_to_target_recursive')
        m.handlers[int(manifest['patch_symbols']['stock_quicksettings_trampoline'],16)]='stock_quicksettings'
        icon=m.node('image','img_'+radio)
        win=m.node('dialog','statusbar_dialog',[icon,m.node('image','img_lock'),m.node('label','label_lock')])
        m.top=win
        m.call(address=HOOKS['dialog_statusbar_dialog_init'][0],args=(win,0,0,0),gap=0)
        def down(): qs_down(m,icon)
        def dispatch(kind,x=30):
            m.word(m.event+O['EVENT_X'],x); m.word(m.event+O['EVENT_Y'],40)
            return m.call(key=x,address=HOOKS['widget_dispatch'][0],args=(icon,m.event,0,0),event_type=kind,gap=0)
        return m,icon,win,down,dispatch
    m,icon,win,down,dispatch=quick_page(); down()
    m.advance(O['RATE_HOLD_MS']-1); assert not m.opened
    dispatch(O['EVT_POINTER_UP_BEFORE']); assert not m.timers
    assert dispatch(O['EVT_CLICK'])==0 and any(c[0]=='stock_dispatch' for c in m.calls)
    m.advance(O['RATE_HOLD_MS']); assert not m.opened; passed()
    m,icon,win,down,dispatch=quick_page(); down(); m.advance(O['RATE_HOLD_MS'])
    assert m.opened==[(page,None)] and [c[1:3] for c in m.calls if c[0]=='dialog_quit']==[(win,0)]
    assert any(c[0]=='widget_dispatch_event_to_target_recursive' for c in m.calls)
    assert dispatch(O['EVT_CLICK'])==11 and not any(c[0]=='stock_dispatch' for c in m.calls)
    # A later touch can tap the same icon normally.
    m.top=win; down(); dispatch(O['EVT_POINTER_UP_BEFORE']); assert dispatch(O['EVT_CLICK'])==0; passed()
    if radio=='playset':  # pulled down over the EQ page, the top window: the hold only closes the panel, no second EQ page
        m,icon,win,down,dispatch=quick_page(); m.nodes[m.wm]=dict(type='window_manager',name='',children=[m.node('window','equalizer_page'),win],visible=1)
        down(); m.advance(O['RATE_HOLD_MS'])
        assert not m.opened and [c[1:3] for c in m.calls if c[0]=='dialog_quit']==[(win,0)]; passed()
    for kind in (O['EVT_POINTER_MOVE_BEFORE'],O['EVT_POINTER_ABORT'],O['EVT_KEY_DOWN_BEFORE']):
        m,icon,win,down,dispatch=quick_page(); down(); dispatch(kind,x=50)
        m.advance(O['RATE_HOLD_MS']); assert not m.opened, (kind,m.opened)
    for kind in (O['EVT_DESTROY'],O['EVT_WINDOW_CLOSE'],O['EVT_WINDOW_BACKGROUND']):
        m,icon,win,down,dispatch=quick_page(); down(); f,ctx=m.handler(win,kind)
        m.call(address=f,args=(ctx,m.event,0,0),event_type=kind,gap=0)
        m.advance(O['RATE_HOLD_MS']); assert not m.opened
    m,icon,win,down,dispatch=quick_page(); down(); m.top=m.node('window','other')
    m.advance(O['RATE_HOLD_MS']); assert not m.opened
    m,icon,win,down,dispatch=quick_page(); m.timer_fail=True; down()
    assert dispatch(O['EVT_CLICK'])==0 and not m.opened; passed()

# Battery & Charging on Power. Turning off Charge Limit cancels this cable's Full Charge Once.
m,rows,texts,icons,click=settings_page('display','scroll_view_display',sub=DISPLAY_CHARGING)
assert switch_image(m,rows[0])==switch_image(m,rows[1])=='switch_off'
assert icons==['usb_chargeswitch']*3+['system_powermanager'] and all(m.nodes[r]['style']=='s_listitem_black' for r in rows)
assert texts()==['Charge Limit (80%)','Full Charge Once','USB DAC Charging: Off','Battery History']
assert click(0)==[(1,'Q2POD','CHARGELIMIT')] and texts()[0]==f"Charge Limit ({O['CHARGE_STOP']}%)"
m.byte(syms['g_usbdet_value'],1)
assert click(1)==[] and switch_image(m,rows[1])=='switch_on'
assert click(0)==[(0,'Q2POD','CHARGELIMIT')] and switch_image(m,rows[1])=='switch_off'; passed()
# In-Vehicle Mode keeps stock's byte and key and clears its state byte.
m,rows,texts,icons,click=settings_page('power','scroll_view_powermanager')
assert texts()==['Standby Limit: Standby Off','Battery & Charging','Smart Wi-Fi','system_carmode']
assert icons==['system_powermanager','usb_chargeswitch','wifiset_wifi','system_carmode']
assert m.handler(m.nodes[rows[1]]['children'][0],O['EVT_CLICK'])==(payload_syms['display_open'],DISPLAY_CHARGING)
assert switch_image(m,rows[2])==switch_image(m,rows[3])=='switch_off'
m.byte(syms['g_carmode_state'],1)
assert click(3)==[(1,'SYSSET','CARMODE')] and m.u.mem_read(syms['g_carmode'],1)==b'\1' and m.u.mem_read(syms['g_carmode_state'],1)==b'\0' and switch_image(m,rows[3])=='switch_on'
assert click(3)==[(0,'SYSSET','CARMODE')] and m.u.mem_read(syms['g_carmode'],1)==b'\0' and switch_image(m,rows[3])=='switch_off'; passed()
# Standby limit (its alarm with the power poll's tests): with Auto-standby on, each click steps to the next
# limit, then Off. Off, a click only toasts (test/fw/test_nav_painters.py).
class AutoStandby(QueueMachine):
    def __init__(self): super().__init__(); self.byte(syms['g_standbyflag'],1)
m.byte(syms['g_standbyflag'],1)
limits=[f'Standby Limit: {hours} h' for hours in (1,8,12,24)]
for v,want in zip((1,2,4,3,0),[*limits,'Standby Limit: Off']):
    assert click(0)==[(v,'Q2POD','STANDBYLIMIT')] and texts()[0]==want
passed()
# Volume guard (#46; its wheel engine in test/playback.py): off by default, the dark wheel as stock;
# the row saves VOLGUARD and sets wheel_guard, which the encoder thread reads.
m,rows,texts,icons,click=settings_page('display','scroll_view_display',stock_rows=3,sub=3)
assert texts()==['Wheel Sensitivity: 50%','Hold Return: Recent','Shortcut Gesture','Single Press Scrub','Keyboard','system_keytone','Click With Headphones','system_keylock','Wake: Single Press','Volume Guard']  # stock's two by key, for their translations
assert icons==['system_display','playset_folderjump','playset_folderjump','playset_covermode','system_language','system_keytone','system_keytone','system_keylock','system_keylock','system_keylock']
guard=lambda: m.get(payload_syms['wheel_guard'])
guard_row=texts().index('Volume Guard')
assert guard()==0 and click(guard_row)==[(1,'Q2POD','VOLGUARD')] and guard()==1
assert click(guard_row)==[(0,'Q2POD','VOLGUARD')] and texts()[guard_row]=='Volume Guard' and guard()==0; passed()
# Fast Navigation (Display → Cover Flow): off by default; the row saves BIGLIBRARY, and Cover
# Flow reads it at once (pod_value(POD_BIG_LIB): letters, years and half copies); a stored value other than 1 is off.
bm,brows,btexts,bicons,bclick=settings_page('display','scroll_view_display',stock_rows=3,sub=2)
k=btexts().index('Fast Navigation')
assert bicons[k]=='playset_covermode',(btexts(),bicons)
big=lambda bm: bm.call(address=payload_syms['pod_value'],args=(POD['POD_BIG_LIB'],0,0,0),gap=0)
assert big(bm)==0 and bclick(k)==[(1,'Q2POD','BIGLIBRARY')] and btexts()[k]=='Fast Navigation' and big(bm)==1
assert bclick(k)==[(0,'Q2POD','BIGLIBRARY')] and btexts()[k]=='Fast Navigation' and big(bm)==0; passed()
for v,on in (('1',1),('2',0),('0',0)):
    bm,*_=settings_page('display','scroll_view_display',{'BIGLIBRARY':v},stock_rows=3,sub=2)
    assert big(bm)==on,v
passed()
# The independent duration switch is off, persists on/off, and cancels on off.
dm,drows,dtexts,dicons,dclick=settings_page('display','scroll_view_display',{'SCANDURATIONS':'0'},stock_rows=3,sub=2)
assert dtexts()[4]=='Scan Song Durations'
assert dclick(4)==[(1,'Q2POD','SCANDURATIONS')]
assert dclick(4)==[(0,'Q2POD','SCANDURATIONS')]; passed()
# The browsing-position indicator is optional, off by default, and persists independently.
pm,prows,ptexts,picons,pclick=settings_page('display','scroll_view_display',stock_rows=3,sub=2)
k=ptexts().index('Position Bar')
position_on=lambda pm: pm.call(address=payload_syms['pod_value'],args=(POD['POD_CF_POSITION'],0,0,0),gap=0)
assert position_on(pm)==0 and pclick(k)==[(1,'Q2POD','CFPOSITION')] and position_on(pm)==1
assert pclick(k)==[(0,'Q2POD','CFPOSITION')] and position_on(pm)==0
for v,on in (('1',1),('2',0),('0',0)):
    pm,*_=settings_page('display','scroll_view_display',{'CFPOSITION':v},stock_rows=3,sub=2)
    assert position_on(pm)==on,v
passed()
# Hide Duplicate Albums and Hide Duplicate Songs are on by default. Each saves its own key.
# A stored value other than 0 is on. settings_pages checks the order of the Cover Flow rows.
dup=lambda um,pod: um.call(address=payload_syms['pod_value'],args=(POD[pod],0,0,0),gap=0)
for row,key,pod in (('Hide Duplicate Albums','CFDUPALBUMS','POD_CF_DUP_ALBUMS'),('Hide Duplicate Songs','CFDUPSONGS','POD_CF_DUP_SONGS')):
    um,urows,utexts,uicons,uclick=settings_page('display','scroll_view_display',stock_rows=3,sub=2)
    k=utexts().index(row)
    assert uicons[k]=='playset_covermode',(utexts(),uicons)
    assert dup(um,pod)==1 and uclick(k)==[(0,'Q2POD',key)] and dup(um,pod)==0
    assert uclick(k)==[(1,'Q2POD',key)] and dup(um,pod)==1
    for v,on in (('1',1),('2',1),('0',0)):
        um,*_=settings_page('display','scroll_view_display',{key:v},stock_rows=3,sub=2)
        assert dup(um,pod)==on,(key,v)
passed()
# Log Failed Artwork (build_art names an album whose ffmpeg was stopped in q2-crash.log): off by
# default, saves CFARTLOG, read at once; a stored value other than 1 is off.
lm,lrows,ltexts,licons,lclick=settings_page('display','scroll_view_display',stock_rows=3,sub=2)
k=ltexts().index('Log Failed Artwork')
assert licons[k]=='playset_covermode',(ltexts(),licons)
art_log=lambda lm: lm.call(address=payload_syms['pod_value'],args=(POD['POD_CF_ART_LOG'],0,0,0),gap=0)
assert art_log(lm)==0 and lclick(k)==[(1,'Q2POD','CFARTLOG')] and art_log(lm)==1
assert lclick(k)==[(0,'Q2POD','CFARTLOG')] and art_log(lm)==0
for v,on in (('1',1),('2',0),('0',0)):
    lm,*_=settings_page('display','scroll_view_display',{'CFARTLOG':v},stock_rows=3,sub=2)
    assert art_log(lm)==on,v
passed()
# Buttons Lock opens stock's page, as its row on System did. Key Tone, System's stock row before
# (0x4cc59c): its byte and key; Click With Headphones shows while it is on, and saves IPOD KEYTONEHP.
assert click(texts().index('system_keylock'))==[] and m.opened[-1]==('systemset/keylock_page',None)
hp_row=texts().index('Click With Headphones')
hp=rows[hp_row]; assert m.nodes[hp]['visible']==0
for on in (1,0):
    assert click(texts().index('system_keytone'))==[(on,'SYSSET','KEYTONE')] and m.u.mem_read(syms['g_keytone_flag'],1)==bytes([on]) and m.nodes[hp]['visible']==on
assert click(hp_row)==[(1,'IPOD','KEYTONEHP')]; passed()
# Wake (docs/internals.md#wake): screen off, a lone centre press and its release never reach the UI;
# a second press within WAKE_MS passes, press and release. Other keys, the screen on, or the
# setting off pass untouched, except one more centre press within WAKE_MS of the waking one (#45).
inp=HOOKS['window_manager_dispatch_input_event'][0]; m.handlers[inp+12]='stock_input'
def wake(kind,key=O['KEY_CENTER'],gap=0):
    m.calls=[]; assert m.call(key,address=inp,args=(m.wm,m.event,0,0),event_type=kind,gap=gap,clear=False)==0
    return any(c[0]=='stock_input' for c in m.calls)
DOWN,UP=O['EVT_KEY_DOWN'],O['EVT_KEY_UP']
m.byte(syms['g_backlight_status'],0)
assert wake(DOWN,gap=1000) and wake(UP)  # setting off: as stock
RET,LONG=O['KEY_RETURN'],O['EVT_KEY_LONG']
def back_dark(): return not any(wake(t,RET,gap=1000) for t in (DOWN,LONG,UP))  # Back does nothing dark (#28)
assert back_dark()
m.byte(O['BOOT_KEY_GUARD'],1); assert wake(DOWN,gap=1000) and m.u.mem_read(O['BOOT_KEY_GUARD'],1)==b'\0' and wake(UP)  # Single press wakes after Standby
# md-gpio-keys repeats DOWN at ~258 ms, then every 50 ms. AWTK generates LONG downstream
# of ringnav_input from the first DOWN it receives, never through wake_gate itself.
class WakeMachine(Machine):
    def __init__(self,double=False):
        super().__init__(); self.config['WAKEDOUBLE']=str(int(double)); self.held_at=None
        self.handlers[inp+12]='stock_input'; self.handlers[sleep_hook+12]='stock_sleep'
        self.mock('awake_screen','getFormatString','navigator_to_with_context')
        self.byte(syms['g_backlight_status'],0)
        self.call(address=sleep_hook,args=(0,0,0,0),gap=0)
    def key(self,kind,gap=0):
        self.calls=[]
        self.call(O['KEY_CENTER'],address=inp,args=(self.wm,self.event,0,0),event_type=kind,gap=gap,clear=False)
        passed=any(c[0]=='stock_input' for c in self.calls)
        if passed and kind==DOWN and self.held_at is None: self.held_at=self.now
        if kind==UP: self.held_at=None
        return passed
    def long(self):
        # Stock's default long timer is 1000 ms after an accepted down. Its callback bypasses inp.
        assert self.held_at is not None and self.now-self.held_at>=1000
        self.calls=[]
        self.call(O['KEY_CENTER'],address=syms['on_wm_keylong_fun'],event_type=LONG,gap=0,clear=False)
        assert any(c[0]=='awake_screen' for c in self.calls) and any(c[0]=='navigator_to_with_context' for c in self.calls)
for double in (False,True):
    for duration in (258,458,708):
        w=WakeMachine(double)
        if double: assert not w.key(DOWN,1000) and not w.key(UP,50)
        assert w.key(DOWN,100)
        assert w.key(DOWN,258), 'a waking hold must keep its first repeat'
        for _ in range(258,duration,50): assert w.key(DOWN,50)
        assert w.key(UP,10), 'a waking hold must keep the release that lights the screen'
    # A fresh Standby guard identifies an accepted down whose release never arrived.
    w=WakeMachine(double)
    if double: assert not w.key(DOWN,1000) and not w.key(UP,50)
    assert w.key(DOWN,100) and w.key(DOWN,258)
    w.byte(O['BOOT_KEY_GUARD'],1)
    assert w.key(DOWN,1000)==(not double) and w.key(UP,50)==(not double)
    assert w.u.mem_read(O['BOOT_KEY_GUARD'],1)==b'\0'
    # Standby may also lose a blocked press's release; consume its new guard once, not on repeats.
    w=WakeMachine(double)
    if not double:
        assert w.key(DOWN,100) and w.key(UP,50)
        w.byte(syms['g_backlight_status'],1)
    assert not w.key(DOWN,100)
    w.byte(syms['g_backlight_status'],0); w.byte(O['BOOT_KEY_GUARD'],1)
    assert w.key(DOWN,1000)==(not double)
    assert w.u.mem_read(O['BOOT_KEY_GUARD'],1)==b'\0'
    for gap in (258,50,750): assert w.key(DOWN,gap)==(not double)
    assert w.key(UP,10)==(not double)
    if double:
        assert not w.key(DOWN,100) and not w.key(UP,50)
        assert w.key(DOWN,100) and w.key(UP,50)
    # A blocked press stays blocked beyond WAKE_MS: holding adds no new wake gesture.
    for blind_second in (False,True):
        if not double and not blind_second: continue
        w=WakeMachine(double)
        if blind_second:
            if double: assert not w.key(DOWN,1000) and not w.key(UP,50)
            assert w.key(DOWN,100) and w.key(UP,50)
            w.byte(syms['g_backlight_status'],1)
        assert not w.key(DOWN,100) and not w.key(DOWN,258)
        for _ in range(25): assert not w.key(DOWN,50)
        assert w.held_at is None and not w.key(UP,10)
    # Accepted Single presses and eligible Double presses retain stock long-press power-off.
    w=WakeMachine(double)
    if double: assert not w.key(DOWN,1000) and not w.key(UP,50)
    assert w.key(DOWN,100) and w.key(DOWN,258)
    for _ in range(15): assert w.key(DOWN,50)
    w.long()
    assert w.key(UP,10)
passed()
def eaten():  # blind presses and their repeats stay dropped with the release
    m.byte(syms['g_backlight_status'],1)
    r=not wake(DOWN,gap=100) and not wake(UP,gap=50) and not wake(DOWN,gap=50) and not wake(DOWN,gap=258)
    r=r and not wake(DOWN,gap=750) and not wake(UP)
    m.byte(syms['g_backlight_status'],0); return r
assert eaten() and wake(DOWN,gap=O['WAKE_MS']) and wake(UP)  # a blind double press only wakes
m.byte(syms['g_backlight_status'],1); assert not wake(DOWN,gap=100) and not wake(UP,gap=50); m.byte(syms['g_backlight_status'],0)
assert wake(DOWN,gap=1000) and wake(UP)  # a new press does not inherit the dropped press's flag
wake_row=texts().index('Wake: Single Press')
assert click(wake_row)==[(1,'Q2POD','WAKEDOUBLE')] and texts()[wake_row]=='Wake: Double Press' and back_dark()
assert not wake(DOWN,gap=1000) and not wake(UP,gap=50)  # a pocket bump
assert wake(DOWN,gap=100) and wake(UP,gap=50) and eaten()  # the double press; a third only wakes
assert not wake(DOWN,gap=O['WAKE_MS']) and not wake(UP) and not wake(DOWN,gap=O['WAKE_MS']) and not wake(UP)  # too slow
assert wake(DOWN,O['KEY_PLAY'],gap=1000) and wake(UP,O['KEY_PLAY']) and wake(UP,O['KEY_NEXT'])  # media and wheel work dark
m.byte(syms['g_backlight_status'],1); assert wake(DOWN,gap=1000) and wake(UP) and all(wake(t,RET,gap=1000) for t in (DOWN,LONG,UP)); passed()
# Centre + Return runs the stock pull-down in either order. Its last release opens or closes it once.
for first,second in ((O['KEY_CENTER'],RET),(RET,O['KEY_CENTER'])):
    chord=Machine(); chord.handlers[inp+12]='stock_input'
    chord.config['CENTRERETURN']='14'
    chord.handlers.pop(syms['on_wm_tsmove_fun'])
    chord.top=chord.node('window','playing_page')
    def press_pair():
        for kind,key in ((DOWN,first),(DOWN,second),(UP,first),(UP,second)):
            chord.call(key,address=inp,event_type=kind,gap=70,clear=False)
    press_pair()
    assert [chord.text(c[1]) for c in chord.calls if c[0]=='navigator_to']==['dialog/statusbar_dialog']
    assert chord.get(syms['g_dropdown_menu_state'])==1
    chord.top=chord.node('dialog','statusbar_dialog')
    chord.word(syms['g_dropdown_menu_state'],3)
    press_pair()
    assert quits(chord)==[(chord.top,0)]
passed()
# With Centre + Return off by default, a loose wheel's Centre under Return is still dropped whole.
# Centre held first, or long after Return's press (a lost release), passes.
assert wake(DOWN,RET,gap=1000) and not wake(DOWN,gap=30) and not wake(DOWN,gap=258) and not wake(UP,gap=50) and wake(UP,RET)
assert wake(DOWN,gap=1000) and wake(DOWN,RET,gap=30) and wake(UP) and wake(UP,RET)
assert wake(DOWN,RET,gap=1000) and wake(DOWN,gap=600) and wake(UP) and wake(UP,RET)
assert wake(DOWN,RET,gap=1000) and not wake(DOWN,gap=30) and wake(UP,RET) and wake(DOWN,gap=1000)  # its release lost
assert wake(DOWN,gap=1000) and wake(UP); passed()
# A Return hold's release can ghost a press: one starting within RETURN_GHOST_MS is dropped whole;
# later, or after a short press, it passes.
hold=700
assert wake(DOWN,RET,gap=1000) and wake(UP,RET,gap=hold) and not wake(DOWN,RET,gap=60) and not wake(UP,RET,gap=30)
assert wake(DOWN,RET,gap=1000) and wake(UP,RET,gap=hold) and wake(DOWN,RET,gap=200) and wake(UP,RET,gap=30)
assert wake(DOWN,RET,gap=1000) and wake(UP,RET,gap=100) and wake(DOWN,RET,gap=60) and wake(UP,RET,gap=30)
# The stamp rounds up (| 1): a ghost in the same even millisecond as the release is still inside the window.
assert wake(DOWN,RET,gap=1000); m.now+=hold; m.now+=m.now&1
assert wake(UP,RET,gap=0) and not wake(DOWN,RET,gap=0) and not wake(UP,RET,gap=30); passed()
# A hold whose release stock never saw (the windows closing under it) leaves its release latch armed, which would swallow
# the next short Return: a new press clears it, a held press's repeats and a ghost (dropped whole) do not.
LATCH=O['RETURN_RELEASE_LATCH']
assert wake(DOWN,RET,gap=1000); m.byte(LATCH,1); assert wake(DOWN,RET,gap=100) and m.u.mem_read(LATCH,1)==b'\1'
assert wake(UP,RET,gap=hold) and not wake(DOWN,RET,gap=60) and m.u.mem_read(LATCH,1)==b'\1' and not wake(UP,RET,gap=30)
assert wake(DOWN,RET,gap=200) and m.u.mem_read(LATCH,1)==b'\0' and wake(UP,RET,gap=30); passed()
# The symptom: left armed, stock's filter eats a short Return's release and Home does nothing; the new press clears it, and that first release reaches Home.
def home_after_hold(press):
    h=NavigationMachine(); view,_=home_list(h); h.order=[h.top]; h.sync_order(); h.paint(view)
    for _ in range(3): h.call()
    assert h.selected(view)==3; h.byte(LATCH,1); h.handlers[inp+12]='stock_input'
    if press: h.call(RET,address=inp,args=(h.wm,h.event,0,0),event_type=DOWN,gap=1000,clear=False)
    h.call(RET); return h.selected(view)
assert home_after_hold(False)==3 and home_after_hold(True)==0; passed()
# Every edge button guards Centre as Return does: a thumb on the rim closes Centre with Play/Pause,
# Previous or Next too. Centre pressed first passes, but an edge press within CHORD_MS of it ends
# Centre's hold timer, so stock's Centre hold (Shut Down) never comes; a later one leaves it.
for k in (O['KEY_PLAY'],O['KEY_BACK_BTN'],O['KEY_FWD_BTN']):
    assert wake(DOWN,k,gap=1000) and not wake(DOWN,gap=30) and not wake(UP,gap=50) and wake(UP,k),k
hold_timer=payload_syms['ringnav_hold_timer']
def centre_hold(): return m.call(address=hold_timer,args=(0x1234,m.wm,1000,O['KEY_CENTER']),gap=0,clear=False)
FWD=O['KEY_FWD_BTN']
assert wake(DOWN,gap=1000); t=centre_hold(); assert t in m.timers
assert wake(DOWN,FWD,gap=100) and t not in m.timers and wake(UP,gap=50) and wake(UP,FWD)
assert wake(DOWN,gap=1000); t=centre_hold(); assert wake(DOWN,FWD,gap=600) and t in m.timers
m.timers.pop(t); assert wake(UP,gap=50) and wake(UP,FWD)
# The stamp rounds up (| 1): an edge press in the same even millisecond as Centre's still ends the hold.
m.now+=1000; m.now+=m.now&1; assert wake(DOWN,gap=0); t=centre_hold()
assert wake(DOWN,FWD,gap=0) and t not in m.timers and wake(UP,gap=50) and wake(UP,FWD); passed()
# A lost release (Standby while held) leaves the guards whole: a press long after its button's last
# event is a new press, while repeats within 258 ms of each other are still the first press.
assert wake(DOWN,FWD,gap=1000) and wake(DOWN,FWD,gap=1000) and not wake(DOWN,gap=30) and not wake(UP,gap=50) and wake(UP,FWD)
assert wake(DOWN,FWD,gap=1000) and wake(DOWN,FWD,gap=258) and wake(DOWN,FWD,gap=258) and wake(DOWN,gap=100) and wake(UP,gap=50) and wake(UP,FWD)
assert wake(DOWN,gap=1000) and wake(DOWN,gap=1000); t=centre_hold()  # Centre's release lost
assert wake(DOWN,FWD,gap=100) and t not in m.timers and wake(UP,gap=50) and wake(UP,FWD); passed()
# Standby's resume (STANDBY_WAKE, device_standby's awake_screen) stays dark in both modes, so the
# resuming key acts as dark (#27); a wake press clears stock's resume guard, which would drop its release.
from build import STANDBY_WAKE
assert struct.unpack_from('<I',demo,fileoff(demo,STANDBY_WAKE[0]))[0]==STANDBY_WAKE[2]
m.byte(syms['g_backlight_status'],0)
m.byte(O['BOOT_KEY_GUARD'],1); assert not wake(DOWN,gap=1000) and not wake(UP,gap=50) and m.u.mem_read(O['BOOT_KEY_GUARD'],1)==b'\0'
assert wake(DOWN,gap=100) and m.u.mem_read(O['BOOT_KEY_GUARD'],1)==b'\0' and wake(UP,gap=50)
assert click(wake_row)==[(0,'Q2POD','WAKEDOUBLE')] and texts()[wake_row]=='Wake: Single Press'; passed()
# Stock V1.39's Show Navigation Bar and Wheel Function stay where Q2 Pod's themes and wheel need them (build.py
# NAV_SHOWN, WHEEL_MODE): config_init's own code, from its NAVHIDE read to past its WHEELMODE store, leaves the bar
# shown and Volume Mode whatever the keys hold, missing included (stock reads a missing WHEELMODE as 0). Neither is written.
for held in ({},{'WHEELMODE':'0','NAVHIDE':'1'},{'WHEELMODE':'1','NAVHIDE':'0'},{'WHEELMODE':'7','NAVHIDE':'7'}):
    for patched in (True,False):
        c=Machine(patched); c.config.update(held); before=dict(c.config); c.byte(syms['g_navhide_flag'],1); c.byte(syms['g_wheelmode'],0)
        for r,v in ((UC_MIPS_REG_SP,0x7000f000),(UC_MIPS_REG_S0,c.alloc(0x100)),(UC_MIPS_REG_S1,0x780000),(UC_MIPS_REG_S4,0x780000),(UC_MIPS_REG_S2,c.string('0'))):
            c.u.reg_write(r,v)
        c.word(0x7000f000+0x18,GP); c.u.emu_start(0x5085b0,0x50866c,count=100000)
        assert c.u.reg_read(UC_MIPS_REG_PC)==0x50866c and [r[:3] for r in c.config_reads]==[('/mnt/data/config.ini','SYSSET',k) for k in ('NAVHIDE','WHEELMODE')]
        stock=tuple(int(v) if v in ('0','1') else 0 for v in (held.get('NAVHIDE','0'),held.get('WHEELMODE','0')))
        assert (c.u.mem_read(syms['g_navhide_flag'],1)[0],c.u.mem_read(syms['g_wheelmode'],1)[0])==((0,1) if patched else stock),(held,patched)
        assert c.config==before
passed()
# Every unit boots in English (build.py LANGUAGE_EN): config_init's own code, from its LANGUAGE read to its g_language
# store, gives en_US's index, 2, whatever an older version saved, missing included (stock's 0, Simplified Chinese). The
# key is not written; a missing one still sets g_guideflag, which coverflow_home clears.
for held in ({},{'LANGUAGE':'0'},{'LANGUAGE':'2'},{'LANGUAGE':'6'}):
    for patched in (True,False):
        c=Machine(patched); c.mock('puts@GLIBC_2.0'); c.config.update(held); before=dict(c.config); c.byte(syms['g_language'],9); c.byte(syms['g_guideflag'],0)  # puts: stock's note of a missing key
        for r,v in ((UC_MIPS_REG_SP,0x7000f000),(UC_MIPS_REG_S0,c.alloc(0x100)),(UC_MIPS_REG_S1,0x780000),(UC_MIPS_REG_S4,0x780000),(UC_MIPS_REG_S2,c.string('0')),(UC_MIPS_REG_S6,1)):
            c.u.reg_write(r,v)
        c.word(0x7000f000+0x18,GP); c.u.emu_start(0x508280,0x508300,count=100000)
        assert c.u.reg_read(UC_MIPS_REG_PC)==0x508300 and [r[:3] for r in c.config_reads]==[('/mnt/data/config.ini','SYSSET','LANGUAGE')]
        assert c.u.mem_read(syms['g_language'],1)[0]==(2 if patched else int(held.get('LANGUAGE','0'))),(held,patched)
        assert c.u.mem_read(syms['g_guideflag'],1)[0]==(not held) and c.config==before,(held,patched)
passed()
# Stock's Japanese leaves the lists' order alone (build.py JAPANESE_ORDER): stock's
# set_jplanguage, which switch_language hands 1 for Japanese, leaves its byte 0 whatever it is handed and whatever the
# byte held, where stock's own stores what it is handed. Every register but $zero holds a value whose low byte is not 0,
# so a store of any other register shows.
from build import JAPANESE_ORDER
assert struct.unpack_from('<I',demo,fileoff(demo,JAPANESE_ORDER[0]))[0]==JAPANESE_ORDER[2]
for patched in (True,False):
    for held,pick in ((0,1),(1,1),(1,0),(0,0)):
        c=Machine(patched); c.byte(0xa55d5d,held)
        for r in range(UC_MIPS_REG_1,UC_MIPS_REG_31+1): c.u.reg_write(r,0x5a5a5a5a)
        for r,v in ((UC_MIPS_REG_A0,pick),(UC_MIPS_REG_T9,syms['set_jplanguage']),(UC_MIPS_REG_RA,0x1000004)): c.u.reg_write(r,v)
        c.u.emu_start(syms['set_jplanguage'],0x1000004,count=100)
        assert c.u.reg_read(UC_MIPS_REG_PC)==0x1000004 and c.u.mem_read(0xa55d5d,1)[0]==(0 if patched else pick),(patched,held,pick)
passed()
# Home binds no key-up of its own (build.py HOME_KEYUP): stock V1.39's home_page_init gives the page one, whose Return
# opens Now Playing, where Home's keys are ringnav's. The word that goes is a `jalr $25`, which tens of thousands of
# stock's calls are, so the build's check can't tell this call from another. home_page_init's own code, from the
# event's load to the call's delay slot, which loads the handler: stock binds EVT_KEY_UP to it here (one of the page's
# two binds; the other, at 0x5388d0, is the window manager's dispatch); patched, the same handler is loaded and nothing
# is bound. The window starts at the call's argument setup (HOME_KEYUP[0]-0x18): re-derive it if the site moves. Its
# Return is on_home_playing_onclick.
assert home_keyup(True)[0]==[] and home_keyup(False)[0]==[(O['EVT_KEY_UP'],home_keyup(True)[1])]
assert home_return(home_keyup(True)[1])==(0xb,['on_home_playing_onclick']); passed()
# Buttons lock acts only with the screen off (build.py KEYLOCK_LIT): stock V1.39's on_wm_keyup_before_fun
# applies it on the lit lock window too, where Q2 Pod's wheel and keys already have their own rules. Its own test, from
# the backlight's byte, with Next under lock mode 1: locked, it leaves by the STOP exit; else it goes on to 0x4f2dfc.
assert [lock_applies(True,*s) for s in ((0,0),(0,1),(1,0),(1,1))]==[True,True,False,False] and not lock_applies(True,0,0,on=0)
assert [lock_applies(False,*s) for s in ((0,0),(0,1),(1,0),(1,1))]==[True,True,False,True]; passed()
# A press the window in front changed under stays ended until its release (build.py KEY_ABORTED, #303).
# Stock's own input_device_status, a held Play/Pause: its press, its hold, the window change (the abort a window's open
# event makes), the button's next repeat, time for another hold, its release. Stock V1.39 takes the repeat as a new press:
# a key-down with a new time, a second hold, and the release delivered, which played or paused under the hold's menu.
# Patched, the window gets none of the three and the record is free again at the release; with no window change a
# repeat and the release go through, on either.
down,up=['widget_on_keydown'],['widget_on_keyup']
assert held_key(True)==[down,down,[],0,[],[],0] and held_key(False)==[down,down,down,1250,down,up,0]
for patched in (True,False): assert held_key(patched,changed=False)==[down,down,down,0,[],up,0],patched
passed()
# A hold let go inside its own dispatch, as Centre's is in Shut Down?'s modal loop, leaves its record clear (build.py
# KEY_EMITTED): stock's own timer and key-down mark the empty record emitted, so the Play/Pause hold after it is never
# dispatched; patched it is, and is marked by its key.
assert hold_after_modal(True)==([(0,0),(O['KEY_PLAY'],O['KEY_PLAY'])],[O['KEY_CENTER'],O['KEY_PLAY']])
assert hold_after_modal(False)==([(0,1),(O['KEY_PLAY'],1)],[O['KEY_CENTER']]); passed()
# A headset's keys are read once (build.py BT_INPUT): stock V1.39's own reader of BlueZ's AVRCP device, which would post
# each press as a button beside headset.c's worker, opens nothing and starts no thread; stock's does both.
for patched in (True,False):
    b=Machine(patched); b.mock('tk_thread_create','tk_thread_start','tk_strdup','close@GLIBC_2.0'); b.mock('tk_calloc','tk_free',prefix='alloc:')
    started=b.call(address=syms['btinput_thread_run'],args=(b.string('/dev/input/event4'),0x1234,0,0),gap=0)
    assert [c[0] for c in b.calls if c[0] in ('open@GLIBC_2.0','tk_thread_create')]==([] if patched else ['open@GLIBC_2.0','tk_thread_create']) and (not started or not patched)
passed()
# AT commands on a USB serial adapter are not read (build.py HOST_UART): stock V1.39's home_page_init adds a 200 ms timer
# that polls /dev/ttyUSB0 and lets its commands switch outputs and pair Bluetooth. home_page_init's own code, from the
# timer's argument setup to the call's delay slot: stock adds on_wm_timer_uartpoll, patched no timer is added.
from build import HOST_UART
for patched in (True,False):
    c=Machine(patched); c.u.reg_write(UC_MIPS_REG_SP,0x7000f000); c.word(0x7000f000+0x10,GP)
    c.u.emu_start(HOST_UART[0]-0x10,HOST_UART[0]+8,count=20)
    assert [x[1:] for x in c.calls if x[0]=='timer_add']==([] if patched else [(syms['on_wm_timer_uartpoll'],0,200)]),patched
passed()
# What stock's own key-up handlers do with a key ringnav lets through, on the pages and dialogs Q2 Pod keeps: stop it,
# or pass it on to on_wm_keyup_fun (stock's volume, screen off and track keys), and the stock function that acts on it.
# In these functions, which hold no patch site, the toast and the confirm stop the wheel and Centre themselves (the
# Shut Down prompt's, #303), with the screen off a handler passes every key on untouched, and Now Playing's handler
# takes Centre, for a screen-off of its own 350 ms on, which NP_CENTRE undoes (below). Each runs alone, lit then dark,
# with g_wheelmode as WHEEL_MODE holds it; whatever it calls answers 0 (no widget, nothing playing) and is named if
# stock exports it, widget lookups aside. Q2 Pod patches none of the others, so stock's own answer the same.
stock_keyups(); passed()
# SyncLink (#113): Eddict Player's keys, which stock posts with main_loop_post_key_event, reach
# stock's lock filters dark with the Buttons lock off; the same keys from the buttons stay locked.
post=HOOKS['main_loop_post_key_event'][0]
class LockMachine(Machine):
    def hook(self,u,address,size,_):
        if self.handlers.get(address)=='stock_input': self.locks.append(self.u.mem_read(syms['g_keylock_flag'],1)[0])
        return super().hook(u,address,size,_)
l=LockMachine(); l.handlers[inp+12]='stock_input'; l.handlers[post+12]='stock_post_key'
l.byte(syms['g_backlight_status'],0); l.byte(syms['g_keylock_flag'],1)
def lock_seen(key,kind,posted=None,gap=0):
    if posted: l.call(address=post,args=(0x1000400,int(kind==DOWN),posted,0),gap=1000)
    l.advance(gap,clear=False); l.word(l.event+O['EVENT_TIME'],l.now); l.locks=[]
    l.call(key,address=inp,args=(l.wm,l.event,0,0),event_type=kind,gap=0)
    return l.locks
for key in (O['KEY_PLAY'],O['KEY_BACK_BTN'],O['KEY_FWD_BTN']):
    assert lock_seen(key,DOWN,key)==[0] and lock_seen(key,UP,key)==[0]
    assert lock_seen(key,DOWN,gap=1000)==[1] and lock_seen(key,UP,gap=1000)==[1]
assert lock_seen(O['KEY_FWD_BTN'],DOWN,O['KEY_PLAY'])==[1] and lock_seen(O['KEY_PLAY'],DOWN)==[0]  # by key
assert lock_seen(O['KEY_PLAY'],UP,O['KEY_PLAY'],gap=1)==[1]  # and by its stamp
assert l.u.mem_read(syms['g_keylock_flag'],1)==b'\1'; passed()
# Play/Pause and Return hold after KEY_HOLD_MS (HOLD_KEYS), every other key at stock's time.
from build import HOLD_KEYS
assert all(struct.unpack_from('<I',demo,fileoff(demo,a))[0]==(new or jal(payload_syms[fn])) for a,_,new,fn in HOLD_KEYS)
for key,ms in ((O['KEY_PLAY'],700),(O['KEY_RETURN'],700),(O['KEY_CENTER'],1000)):
    l.timers={}; l.call(address=payload_syms['ringnav_hold_timer'],args=(0x1234,l.wm,1000,key),gap=0)
    assert [t[3] for t in l.timers.values()]==[ms]
for key in (O['KEY_PLAY'],O['KEY_RETURN']):
    info=l.call(address=payload_syms['ringnav_hold_info'],args=(l.wm,key),gap=0)
    assert struct.unpack('<2i',l.u.mem_read(info,8))==(key,700)
passed()
# Lighting the screen stalls the UI loop about WAKE_MS (stock's on_wm_keyup_fun, the paint), so a
# blind double press's last press is dispatched only after the first lit loop pass: still dropped.
for double in ('0','1'):
    w=Machine(); w.config['WAKEDOUBLE']=double; w.handlers[inp+12]='stock_input'; w.handlers[sleep_hook+12]='stock_sleep'
    def press(kind,gap):
        w.calls=[]; assert w.call(O['KEY_CENTER'],address=inp,args=(w.wm,w.event,0,0),event_type=kind,gap=gap,clear=False)==0
        return any(c[0]=='stock_input' for c in w.calls)
    def loop_pass(): w.call(address=sleep_hook,args=(0x1234,0,0,0),gap=0,clear=False)
    w.byte(syms['g_backlight_status'],0); loop_pass()
    assert double=='0' or not press(DOWN,1000) and not press(UP,50)
    assert press(DOWN,100) and press(UP,50)  # it wakes the screen, the loop stalls, then its first lit pass
    w.byte(syms['g_backlight_status'],1); w.now+=O['WAKE_MS']; loop_pass()
    assert not press(DOWN,0) and not press(UP,50) and press(DOWN,O['WAKE_MS']) and press(UP,50),double
passed()
m,rows,texts,*_=settings_page('power','scroll_view_powermanager',{'CHARGELIMIT':'1','WAKEDOUBLE':'1','VOLGUARD':'1','STANDBYLIMIT':'2'},cls=AutoStandby)
assert texts()==[limits[1],'Battery & Charging','Smart Wi-Fi','system_carmode']
m,rows,texts,*_=settings_page('display','scroll_view_display',{'CHARGELIMIT':'1'},sub=DISPLAY_CHARGING)
assert texts()[0]==f"Charge Limit ({O['CHARGE_STOP']}%)" and switch_image(m,rows[0])=='switch_on'
m,rows,texts,*_=settings_page('display','scroll_view_display',{'WAKEDOUBLE':'1','VOLGUARD':'1'},stock_rows=3,sub=3)
assert texts()[-2:]==['Wake: Double Press','Volume Guard']
assert m.get(payload_syms['wheel_guard'])==1; passed()
m,rows,texts,*_=settings_page('power','scroll_view_powermanager',{'STANDBYLIMIT':'5'},cls=AutoStandby)
assert texts()[0]=='Standby Limit: Off'; passed()  # out of range: Off
