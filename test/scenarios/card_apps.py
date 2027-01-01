"""Card apps' requests: standby, plays, streams, imports and the queue they hand over."""
from q2emu import *

# File Browser: q2-filebrowser from the card's .filebrowser folder, the same page on its own socket.
# Its manifest's qr=1: turned on by its row, its QR code page opens once it answers, the menu behind
# it; opened again while it runs, the menu alone.
FSTATE,FPID='/tmp/q2-filebrowser.state','/tmp/q2-filebrowser'
FMENU=[('remote','','Open on Your Phone','http://192.168.1.23:8000 · PIN 548 001','',''),('info','','Card: 12.3 GB free','of 59.4 GB','',''),
       ('action','readonly','Read Only: Off','The phone can upload, rename, move and delete','',''),
       ('action','stop','Turn Off File Browser','It also turns off after 15 minutes unused','','')]
FLABELS=['File Browser','Open on Your Phone','http://192.168.1.23:8000 · PIN 548 001','Card: 12.3 GB free','of 59.4 GB','Read Only: Off',
         'The phone can upload, rename, move and delete','Turn Off File Browser','It also turns off after 15 minutes unused']
m=FileBrowserMachine(); m.gone(); m.open()
assert m.labels()==["File Browser isn't on the card",'Install it again in Library → App Store'] and not m.systems; m.close(); passed()
m=FileBrowserMachine(); m.open(); assert m.systems==['Q2_APP_DIR=/mnt/mmc/.filebrowser /bin/sh /mnt/mmc/.filebrowser/run'] and m.labels()==['Loading…']
m.worker(); assert m.labels()==['Starting File Browser…']; m.advance(500)
m.files[FSTATE]=bytearray(f"addr=192.168.1.23:8000\nhold=0\nnote=Manage the card's files there\npin=548001\nqr={hexed}\nqrsize=21\nversion=q2f-v1.0\n".encode())
m.answer('ok','refresh','',FMENU); assert m.requests[-1]==('menu',) and m.labels()==FLABELS
qp=m.top; assert m.nodes[qp]['name']=='qrcode_page'
assert {'File Browser','192.168.1.23:8000','548 001',"Manage the card's files there",'Scan with your'}<=set(texts(m,qp)),texts(m,qp)
m.destroy(qp); m.top=m.page
# Asked again while on top: the same rows, and no second code page.
m.advance(2000); m.worker(); assert m.requests[-1]==('menu',) and m.top==m.page and m.labels()==FLABELS; passed()
# Read Only from the Q2; Open on Your Phone shows the code again.
m.pick(2); m.answer('ok','Read only','',[]); assert m.requests[-1]==('readonly',) and m.toasts[-1][3]=='Read only'
m.answer('ok','refresh','',FMENU); m.pick(0); assert m.nodes[m.top]['name']=='qrcode_page'; m.destroy(m.top); m.top=m.page; passed()
# Opened again while it runs (its loop's pid there): nothing started, the menu alone.
m.close(); m.systems=[]; m.files[FPID]=bytearray(b'9'); m.open(); assert not m.systems
m.answer('ok','refresh','',FMENU); assert m.top==m.page and m.labels()==FLABELS; passed()
# Turn Off: its reply toasted, the page left.
m.calls=[]; m.pick(3); m.answer('ok','File Browser off','',[])
assert m.requests[-1]==('stop',) and m.toasts[-1][3]=='File Browser off' and 'navigator_back' in [c[0] for c in m.calls]; m.close()
# Stop Streaming Services stops it too.
m.systems=[]; call_payload(m,'addon_stop'); assert m.systems==['kill 9 2>/dev/null || rm -f /tmp/q2-filebrowser']; passed()

# Go to Album or Go to Artist on a song in a card app's folder (queue_menu.c qm_goto, addon.c
# addon_goto): with goto=1 in its manifest, its page opens on the song's album or artist, op "goto"
# (album or artist, then the song's path), titled by the song's tag; More… keeps both, Back leaves
# the page. Its page open already (the song played from it) is closed first, its late destroy leaving
# the new one alone. Without goto=1, or a song elsewhere, nothing: stock's pages.
QSONG='/mnt/mmc/.qobuz/cache/album-a1/01 First [t1].flac'
m=QobuzMachine(); m.top=m.node('window','playing_page'); m.mock('navigator_back')
assert call_payload(m,'addon_goto',m.string(QSONG),m.string('Record'),1)==1; m.page=m.top
assert m.nodes[m.page]['name']=='addon_page' and m.systems==['Q2_APP_DIR=/mnt/mmc/.qobuz /bin/sh /mnt/mmc/.qobuz/run'] and m.labels()==['Loading…']
m.answer('ok','','40',[('list','artist','The Band','Artist','5',''),('action','play','First','3:20','album-a1:t1','dl:album-a1:t1')])
assert m.requests[-1]==('goto','album',QSONG) and m.labels()==['Record','The Band','Artist','First','3:20','More…',''],m.labels()
m.pick(2); m.answer(*OK,[]); assert m.requests[-1]==('goto','album',QSONG,'40'),m.requests[-1]
m.back(); m.answer('ok','','40',[]); m.back(); assert 'navigator_back' in [c[0] for c in m.calls]; passed()
m=QobuzMachine(); m.open(); m.answer(*OK,[]); old=m.page; m.mock('window_manager_close_window_force')
m.top=m.node('window','playing_page')
assert call_payload(m,'addon_goto',m.string(QSONG),m.string('The Band'),0)==1 and m.top!=old
assert [c[2] for c in m.calls if c[0]=='window_manager_close_window_force']==[old]
m.page=m.top; m.destroy(old); m.answer(*OK,[('info','','No albums','','','')])
assert m.requests[-1]==('goto','artist',QSONG) and m.labels()==['The Band','No albums',''],(m.requests[-1],m.labels()); passed()
m=AppMachine(); assert call_payload(m,'addon_goto',m.string('/mnt/mmc/.soulseek/a.flac'),m.string('A'),1)==0
m=QobuzMachine()
for path in ('/mnt/mmc/Music/a.flac','/mnt/mmc/.qobuz','/mnt/mmc/.Bad_Id/a.flac','/mnt/mmc/.waytoolongforanidxx/a.flac',
             '/mnt/mmc/.abcdefghijklmnop/a.flac'):  # 16 bytes: an id fits 15 and its NUL
    assert call_payload(m,'addon_goto',m.string(path),m.string('A'),1)==0,path
assert not m.systems and m.top!=m.page; passed()

# Sleep timers (q2-podcasts' Sleep Timer, addon.c sleep_read and sleep_check): an app's .sleep holds
# "until <time>" or "end"; Q2 Pod keeps the timer and pauses whatever plays when it is due, or as the
# local track ends, then removes the file (the app's sign it is done). The app removing it cancels;
# playback stopping lets "end" go without pausing.
unlinked=lambda m: [p for p in m.unlinked if p not in ('/tmp/q2-playing','/tmp/q2-player','/tmp/q2-player.queue')]  # addon_playing.c's file goes as playback stops; addon_player.c's, with no player=1 app, at the first poll
m=pod_sleep(); m.files[SLEEP]=bytearray(b'until 86460\n')  # time() is 86400: a minute on
assert not paused(m.poll()); assert not paused(m.poll(30000))
names=m.poll(31000); assert paused(names)==1 and unlinked(m)==[SLEEP],(names,unlinked(m))
m.files.pop(SLEEP); assert not paused(m.poll(60000)); passed()
m=pod_sleep(); m.files[SLEEP]=bytearray(b'until 86460\n'); m.poll(); m.files.pop(SLEEP); m.poll()
assert not paused(m.poll(61000)) and not unlinked(m); passed()  # cancelled by the app
m=pod_sleep(); m.files[SLEEP]=bytearray(b'until 86390\n'); assert paused(m.poll())==1; passed()  # already due, 10 s ago
m=pod_sleep(); m.files[SLEEP]=bytearray(b'until 86000\n'); names=m.poll()  # a minute or more past (a stale file): let go
assert not paused(names) and unlinked(m)==[SLEEP],(names,unlinked(m)); passed()
m=pod_sleep(); m.files[SLEEP]=bytearray(b'until 86460\n'); m.poll(); names=m.poll(200000)  # a Standby past it
assert not paused(names) and unlinked(m)==[SLEEP],(names,unlinked(m)); passed()
m=pod_sleep(); m.files[SLEEP]=bytearray(b'until 86460\n'); m.poll(); m.jump=86400  # Wi-Fi sets the clock a day on
assert not paused(m.poll()) and not unlinked(m); assert paused(m.poll(61000))==1; passed()  # the time left kept
# No time, a number too long, or more than a week away (an app's mistake): dropped, nothing paused.
for bad in (b'until \n',b'until soon\n',b'until 999999999999\n',b'until 9000000\n',b'until 86460s\n'):
    m=pod_sleep(); m.files[SLEEP]=bytearray(bad); names=m.poll()
    assert not paused(names) and unlinked(m)==[SLEEP] and not paused(m.poll(600000)),bad
passed()
# "end" pauses as the track leaves its last 2 s (each is 225 s here) for the next one, which waits at its
# start, or starts over (repeat one). Another track picked, or a seek back, waits for that one's end
# instead: stock refills the same queue for a new one, so a pick looks the same as Next.
m=end_sleep(); m.playtime=224; assert not paused(m.poll(5000))
m.word(O['MCL_POS'],1); m.playtime=0; names=m.poll(); assert paused(names)==1 and unlinked(m)==[SLEEP],names; passed()
m=end_sleep(); m.playtime=224; assert not paused(m.poll()); m.playtime=0  # repeat one: the same one over
names=m.poll(); assert paused(names)==1 and unlinked(m)==[SLEEP],names; passed()
m=end_sleep(); m.word(O['MCL_POS'],2); m.playtime=0; names=m.poll()  # another picked, mid-way
assert not paused(names) and not unlinked(m)
m.playtime=30; assert not paused(m.poll()); m.playtime=5; assert not paused(m.poll())  # a seek back
m.playtime=223; assert not paused(m.poll()); m.word(O['MCL_POS'],0); m.playtime=0
names=m.poll(); assert paused(names)==1 and unlinked(m)==[SLEEP],names; passed()  # that one's end
# Ended by itself (mclNextSong's automatic call, auto_nexts) before its stated length's last seconds: a VBR
# file's length can be overstated.
m=end_sleep(); m.playtime=200; m.poll(); a=payload_syms['auto_nexts']; m.word(a,m.get(a)+1)
m.word(O['MCL_POS'],1); m.playtime=0; names=m.poll(); assert paused(names)==1 and unlinked(m)==[SLEEP],names; passed()
# Stopped a moment (between tracks) keeps it; stopped 3 s lets it go.
m=end_sleep(); m.play=1; assert not paused(m.poll()) and not unlinked(m)
m.play=2; m.playtime=224; m.poll(); m.word(O['MCL_POS'],1); m.playtime=0; assert paused(m.poll())==1; passed()
m=end_sleep(); m.play=1; m.poll(); names=m.poll(3500); assert not paused(names) and unlinked(m)==[SLEEP],names; passed()  # stopped
# A new request replaces the app's own: a time, then "end", pauses at the end only.
m=end_sleep(b'until 86460\n'); assert not paused(m.poll(61000)) and not unlinked(m)
m.playtime=224; m.poll(); m.word(O['MCL_POS'],1); m.playtime=0; assert paused(m.poll())==1; passed()

# Deezer: q2-deezer from the card's .deezer folder. Nothing streams: a press downloads, to Deezer/ on
# the card, and a song on the card, a local row, plays from it as local music (library_lists.c songs_open).
DZSTATE,DZPID='/tmp/q2-deezer.state','/tmp/q2-deezer'
m=DeezerMachine(); m.gone(); m.open()
assert m.labels()==["Deezer isn't on the card",'Install it again in Library → App Store'] and not m.systems; m.close(); passed()
# Started, the menu asked; signed out, its sign-in row opens the code over its status file (and only
# then: Deezer's row doesn't open it by itself).
m=DeezerMachine(); m.open(); assert m.systems==['Q2_APP_DIR=/mnt/mmc/.deezer /bin/sh /mnt/mmc/.deezer/run'] and m.labels()==['Loading…']
m.worker(); assert m.labels()==['Starting Deezer…']; m.advance(500)
DZOUT=[('remote','','Sign In from Your Phone','Press to show the code','',''),('action','stop','Stop Deezer','Downloads carry on next time','','')]
m.files[DZSTATE]=bytearray(f"addr=192.168.1.23:8090\nhold=0\nnote=Paste your Deezer ARL there\npin=135790\nqr={hexed}\nqrsize=21\n".encode())
m.answer('ok','refresh','',DZOUT); assert m.requests[-1]==('menu',) and m.top==m.page
assert m.labels()==['Deezer','Sign In from Your Phone','Press to show the code','Stop Deezer','Downloads carry on next time']
assert [chevron(m,i) for i in range(2)]==[True,False]  # remote opens the QR page
m.pick(0); qp=m.top; assert m.nodes[qp]['name']=='qrcode_page'
assert {'Deezer','192.168.1.23:8090','135 790','Paste your Deezer ARL there'}<=set(texts(m,qp)),texts(m,qp); m.destroy(qp); m.top=m.page; passed()
# Signed in: Play/Pause held on a list downloads all of it; a list's song row, pressed, downloads it.
SONGS='/mnt/mmc/Deezer'
DZMENU=[('local',SONGS+'/','Downloaded Songs','2 songs on the card','',''),('list','tracks','Liked Songs','','liked','download'),
        ('search','','Search Deezer','','',''),('action','stop','Stop Deezer','Downloads carry on next time','','')]
m.advance(2000); m.answer('ok','refresh','',DZMENU)
assert m.labels()==['Deezer','Downloaded Songs','2 songs on the card','Liked Songs','','Search Deezer','','Stop Deezer','Downloads carry on next time'],m.labels()
assert [chevron(m,i) for i in range(4)]==[True,True,False,False]  # a folder and a list open pages; search and actions don't
m.top=m.page; m.status=m.alloc(0x200); m.nodes[m.find('scroll_view')]['_ringnav_index']=1; m.press(80)
assert m.hold()==11; m.answer('ok','Downloading 12 songs','',[])
assert m.requests[-1]==('download','liked') and m.toasts[-1][3]=='Downloading 12 songs'
m.answer('ok','refresh','',DZMENU); m.pick(2); assert m.nodes[m.find('edit')]['tips']=='Search Deezer'
f,ctx=m.handler(m.find('edit'),O['EVT_BLUR']); m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000); m.advance(0,clear=False)
LIKED=[('action','download','Download All','12 songs','liked',''),('action','download','Valerie','Broadcast','liked#5','download'),
       ('local',SONGS+'/Corporeal - Broadcast [6].flac','Corporeal','Broadcast · on the card','','')]
m.pick(1); m.answer('ok','refresh','',LIKED); assert m.requests[-1]==('tracks','liked') and m.labels()[:3]==['Liked Songs','Download All','12 songs'],m.labels()
m.pick(1); m.answer('ok','Downloading','',[]); assert m.requests[-1]==('download','liked#5') and m.toasts[-1][3]=='Downloading'
m.answer('ok','refresh','',LIKED); passed()
# A song on the card plays its folder from it, newest first, as local music: the card's songs only.
names=('Valerie - Broadcast [5].flac','Corporeal - Broadcast [6].flac','.Valerie - Broadcast [5]-1.flac.part')
recs=[m.song(n) for n in names]
for r,n,t in zip(recs,names,(100,200,300)):
    m.word(r+O['REC_PATH'],m.string(f'{SONGS}/{n}')); m.files[f'{SONGS}/{n}']=bytearray(); m.stats[f'{SONGS}/{n}']=t
m.word(recs[2]+O['REC_TYPE'],0)  # a download's .part isn't a song
m.found=recs; m.plays=[]; m.music_tags={f'{SONGS}/{names[1]}':('Corporeal','Broadcast','Tender Buttons','Broadcast',6,1)}
m.handlers[syms['toolsGetMusicInfo']]='c:toolsGetMusicInfo'  # the files' tags, as the mock above reads them
reads=lambda: [c[1] for c in m.calls if c[0]=='toolsGetMusicInfo' and isinstance(c[1],str)]
m.pick(2)
assert [p[2:4] for p in m.plays]==[(0,0xf001)] and m.play_names==['Corporeal - Broadcast [6].flac','Valerie - Broadcast [5].flac'],(m.plays,m.play_names)
assert [m.text(c[1]) for c in m.calls if c[0]=='toolsLoadDirectory'][-1]==SONGS; passed()
# The press reads no tags: each song takes its file's as it starts (card_tags, from ringnav_id3_path, after
# stock copied a library queue's record), the playing record and the parsed tags both, once a queue. A
# folder play's (stock parses its files), a CUE track's (its sheet's, issue #59) and a song without tags are left.
assert not reads(),reads()
q=m.deque([recs[1],recs[0]]); [m.word(r+O['REC_ALBUM'],0) for r in m.items(q)]  # a listing's records
m.word(syms['mcl_pdeqplaylist'],q); m.word(O['MCL_POS'],0); m.word(O['MCL_TYPE'],0xf001)
id3=m.alloc(0xa9c); m.mock('mclGetCueFlag')
def parse(path):
    m.calls=[]; m.call(address=payload_syms['ringnav_id3_path'],args=(id3,m.string(path),0,0),gap=0); return reads()
tags=lambda r: [m.text(m.get(r+O[k])) if m.get(r+O[k]) else '' for k in ('REC_TITLE','REC_ARTIST','REC_ALBUM','REC_ALBUM_ARTIST')]
r=m.items(q)[0]; song=f'{SONGS}/{names[1]}'
assert parse(song)==[song] and m.text(id3)==song
assert [m.text(id3+o) for o in (O['ID3_TITLE'],O['ID3_ARTIST'],O['ID3_ALBUM'],O['ID3_ALBUM']+0x580)]==['Corporeal','Broadcast','Tender Buttons','Broadcast']  # 0x580: the album artist
assert tags(r)==['Corporeal','Broadcast','Tender Buttons','Broadcast'] and (m.get(r+O['REC_TRACK']),m.get(r+O['REC_DISC']))==(6,1)
assert parse(song)==[]; passed()  # once: the record has its album
m.word(O['MCL_POS'],1); r=m.items(q)[1]; before=tags(r)
assert parse(f'{SONGS}/{names[0]}')==[f'{SONGS}/{names[0]}'] and tags(r)==before  # no tags: its record's
m.word(O['MCL_TYPE'],1); assert parse(f'{SONGS}/{names[0]}')==[]  # a folder play
m.word(O['MCL_TYPE'],0xf001); assert parse(f'{SONGS}/{names[1]}')==[]  # not the playing record's path
m.mock('mclGetCueFlag',prefix='one:'); assert parse(f'{SONGS}/{names[0]}')==[]; m.mock('mclGetCueFlag')  # a CUE track
m.music_tags=None; m.handlers[syms['toolsGetMusicInfo']]='toolsGetMusicInfo'; passed()
# Downloaded Songs (its uri a folder) lists them, newest first, labelled as OpenDeezer names them,
# and a row plays from it; a song gone from the card says so.
m.back(); m.answer('ok','refresh','',DZMENU); m.plays=[]; m.pick(0); songs=m.top
assert m.nodes[songs]['name']=='app_songs' and [l for l in m.labels(songs) if l]==['Downloaded Songs','Corporeal - Broadcast','Valerie - Broadcast'],m.labels(songs)
m.click(m.nodes[m.find('scroll_view',songs)]['children'][1])
assert [p[2:4] for p in m.plays]==[(1,0xf001)] and m.play_names==['Corporeal - Broadcast [6].flac','Valerie - Broadcast [5].flac'],(m.plays,m.play_names)
m.destroy(songs); m.top=m.page; m.found=recs[:1]; m.advance(2000); m.answer('ok','refresh','',DZMENU)
m.pick(1); m.answer('ok','refresh','',LIKED); n=len(m.toasts); m.pick(2)
assert m.toasts[n:] and m.toasts[-1][3]=="It isn't on the card any more",m.toasts[n:]; passed()
# Tidal Downloads ends in Clear All Downloads…, which asks first:
# Cancel or Return keeps the songs; Remove deletes the files in .tidal, a .tmp too, but not .cache-size
# (Configuration's cap), and the page lists what is left: none.
T='/mnt/mmc/.tidal'; names=('11-2 A - One.flac','12-2 B - Two.m4a'); recs=[m.song(n) for n in names]
for r,n,t in zip(recs,names,(100,200)):
    m.word(r+O['REC_PATH'],m.string(f'{T}/{n}')); m.files[f'{T}/{n}']=bytearray(); m.stats[f'{T}/{n}']=t
m.files[T+'/13-2 C.flac.tmp']=bytearray(); m.files[T+'/.cache-size']=bytearray(b'2048M'); m.files['/mnt/mmc/Music/keep.flac']=bytearray()
m.tree[T]=[(n,8) for n in (*names,'13-2 C.flac.tmp','.cache-size')]; m.found=recs
assert call_payload(m,'tidal_downloads',0,0)==0; td=m.top; tdrows=lambda: m.nodes[m.find('scroll_view',td)]['children']
LIST=['Tidal Downloads','Download Playing Songs','B - Two','A - One','Clear All Downloads…']  # Download All's row first
assert m.nodes[td]['name']=='tidal_downloads' and [l for l in m.labels(td) if l]==LIST,m.labels(td)
m.plays=[]; m.click(tdrows()[2]); assert [p[2:4] for p in m.plays]==[(1,0xf001)]; m.plays=[]  # a song's row plays from it: A - One, the second
ASK=['Remove Downloads?','2 tracks','Keeps settings','Cancel','Remove']
m.click(tdrows()[3]); assert [l for l in m.labels(td) if l]==ASK,m.labels(td)
m.click(tdrows()[1]); assert [l for l in m.labels(td) if l]==LIST  # Cancel, back on the Clear row
assert m.nodes[m.find('scroll_view',td)]['_ringnav_index']==3
m.click(tdrows()[3]); m.back(td); assert [l for l in m.labels(td) if l]==LIST and m.top==td  # Return is Cancel
m.click(tdrows()[3]); m.found=[]  # stock's listing of the emptied folder
m.click(tdrows()[2]); assert [p for p in m.files if p.startswith(T)]==[T+'/.cache-size'] and '/mnt/mmc/Music/keep.flac' in m.files
assert [l for l in m.labels(td) if l]==['Tidal Downloads','Download Playing Songs']; m.destroy(td); passed()  # its row stays
# Stream mode (q2-deezer's stream.go, addon.c stream_poll): its .play file names a session's folder; its
# first song, once there, plays as a local album does (Now Playing opening); songs that come later join the
# queue's end, as Add to Queue does, while the queue is still the session's; the song playing is left in
# .playing for the app; once another queue plays, the session is left alone.
STREAM='/mnt/mmc/.deezer/stream/1700'
def stream_songs(*names):  # the folder's mtime steps with each change: stream_newer scans only then
    m.tree[STREAM]=[(n,8) for n in names]; rs=[]; m.stats[STREAM]=m.stats.get(STREAM,0)+1
    for n in names:
        if n.endswith('.part'): continue
        r=m.song(n); m.word(r+O['REC_PATH'],m.string(f'{STREAM}/{n}')); m.stats[f'{STREAM}/{n}']=1; rs.append(r)
    m.found=rs; return rs
m.files[DZPID]=bytearray(b'4242')  # running: its loop's pid
m.plays=[]; m.files['/tmp/q2-deezer.play']=bytearray(f'1700 {STREAM}\n'.encode()); stream_songs('01 - Snow [12].flac.part')
m.poll(); m.advance(0); assert not m.plays  # nothing whole yet
recs=stream_songs('01 - Snow [12].flac','02 - Oakwood [13].flac.part')
m.poll(); m.advance(0)
assert [p[2:4] for p in m.plays]==[(0,0xf001)] and m.play_names==['01 - Snow [12].flac'],(m.plays,m.play_names); passed()
m.word(syms['mcl_pdeqplaylist'],m.deque(recs)); m.word(O['MCL_POOL'],m.deque([0],'int')); m.word(O['MCL_POS'],0)
m.poll(); assert m.files['/tmp/q2-deezer.playing']==f'{STREAM}/01 - Snow [12].flac\n'.encode() and len(m.plays)==1
assert m.natural==1 and m.get(payload_syms['press_natural'])==0  # the app's poll, not a press: no wait for the DAC
seen=m.stats[STREAM]; stream_songs('01 - Snow [12].flac','02 - Oakwood [13].flac'); m.stats[STREAM]=seen
m.poll(); assert len(m.names())==1  # the folder's mtime unchanged: not scanned
stream_songs('01 - Snow [12].flac','02 - Oakwood [13].flac','03 - Chateau [14].flac'); m.poll()
assert m.names()==['01 - Snow [12].flac','02 - Oakwood [13].flac','03 - Chateau [14].flac'] and len(m.plays)==1,m.names()
m.word(O['MCL_POS'],1); m.poll(); assert m.files['/tmp/q2-deezer.playing']==f'{STREAM}/02 - Oakwood [13].flac\n'.encode(); passed()
# Played on past the first ones, which the app deleted: a later song still joins, after the last queued.
stream_songs('03 - Chateau [14].flac','04 - Cellar Door [15].flac'); m.poll()
assert m.names()[-2:]==['03 - Chateau [14].flac','04 - Cellar Door [15].flac'] and len(m.names())==4; passed()
# A load of the same queue (stock reloads it) leaves a folder's session going: only a queue whose first song
# is out of its folder ends it, as before playlists came.
m.call(address=syms['mclLoadPlayList'],args=(m.deque(m.items(m.get(syms['mcl_pdeqplaylist']))),0,0xf001,0),gap=0)
stream_songs('04 - Cellar Door [15].flac','05 - Lantern [17].flac'); m.poll()
assert m.names()[-2:]==['04 - Cellar Door [15].flac','05 - Lantern [17].flac'] and len(m.names())==5,m.names(); passed()
# Another queue: no song joins it, and a new session plays again.
m.word(syms['mcl_pdeqplaylist'],m.deque([m.song('Valerie - Broadcast [5].flac')])); stream_songs('05 - Snow [16].flac'); m.poll()
assert m.names()==['Valerie - Broadcast [5].flac'] and len(m.plays)==1
STREAM='/mnt/mmc/.deezer/stream/1800'; m.files['/tmp/q2-deezer.play']=bytearray(f'1800 {STREAM}\n'.encode())
stream_songs('01 - Bloodhound [20].flac'); m.poll(); m.advance(0)
assert len(m.plays)==2 and m.play_names==['01 - Bloodhound [20].flac']; passed()
# Only a hidden folder of the card is played.
m.files['/tmp/q2-deezer.play']=bytearray(b'1900 /mnt/mmc/Music\n'); m.tree['/mnt/mmc/Music']=[('a.flac',8)]; m.poll(); m.advance(0)
assert len(m.plays)==2; passed()
# Any song stock's listing takes streams, not only .flac and .mp3: a new name wakes the scan (but a .part or
# .tmp, still being written), and stock's listing (REC_TYPE 8) says what is a song.
STREAM='/mnt/mmc/.deezer/stream/2000'; m.files['/tmp/q2-deezer.play']=bytearray(f'2000 {STREAM}\n'.encode())
stream_songs('01 - Valerie [5].m4a.tmp'); m.poll(); m.advance(0); assert len(m.plays)==2
stream_songs('01 - Valerie [5].m4a'); m.poll(); m.advance(0)
assert len(m.plays)==3 and m.play_names==['01 - Valerie [5].m4a'],(m.plays,m.play_names); passed()
# A playlist (q2-subsonic's queue.m3u): .play names an .m3u on the card, its lines songs anywhere on the card
# (synced ones in their album folders, streamed ones in the app's folder), played in its order. A song not
# there yet is waited for, and nothing after it is queued before it; # lines, a BOM, CRLF and a path off the
# card are passed over.
SYNC,STR='/mnt/mmc/Navidrome/Broadcast/Tender Buttons','/mnt/mmc/.deezer/stream'; M3U=STR+'/queue.m3u'
def card_song(path,listing=True):
    d,n=path.rsplit('/',1); r=m.song(n); m.word(r+O['REC_PATH'],m.string(path))
    m.files[path]=bytearray(); m.stats[path]=1
    if listing: m.listings.setdefault(d,[]).append(r)
    return r
def m3u(*lines): m.files[M3U]=bytearray(('﻿#EXTM3U\r\n'+''.join(l+'\r\n' for l in lines)).encode()); m.stats[M3U]=m.stats.get(M3U,0)+1
S1,S2,S3,S4=f'{SYNC}/01 - Tears.flac',f'{STR}/02 - Valerie [5].opus',f'{SYNC}/03 - Corporeal.flac',f'{SYNC}/04 - Lunch.flac'
ra,rc=card_song(S1),card_song(S3); m3u(S1,'#EXTINF:182,Broadcast - Valerie',S2,'/etc/passwd',S3)
# From here Now Playing loads the queue it opens with at once, through the real mclLoadPlayList (ringnav_load
# counts it in playback_loads), as stock's playing_page_init does: no queue is written by hand.
m.stock_load=1; loads=lambda: m.get(payload_syms['playback_loads'])
m.plays=[]; m.files['/tmp/q2-deezer.play']=bytearray(f'2100 {M3U}\n'.encode()); m.poll(); was=loads(); m.advance(0)
assert [p[2:4] for p in m.plays]==[(0,0xf001)] and m.play_names==['01 - Tears.flac'],(m.plays,m.play_names)
assert m.names()==['01 - Tears.flac'] and loads()==was+1,(m.names(),loads(),was)
m.poll(); assert m.names()==['01 - Tears.flac'] and m.files['/tmp/q2-deezer.playing']==f'{S1}\n'.encode(); passed()
# The streamed song lands (renamed into place whole): it and the one after it join the queue's end, in order.
card_song(S2); m.poll(); assert m.names()==['01 - Tears.flac','02 - Valerie [5].opus','03 - Corporeal.flac'],m.names(); passed()
# The app appends to the file (written aside and renamed): the new line joins; queued ones aren't again.
card_song(S4); m3u(S1,S2,'/etc/passwd',S3,S4); m.poll()
assert m.names()==['01 - Tears.flac','02 - Valerie [5].opus','03 - Corporeal.flac','04 - Lunch.flac'],m.names()
m.word(O['MCL_POS'],1); m.poll(); assert m.files['/tmp/q2-deezer.playing']==f'{S2}\n'.encode(); passed()
# A file there that stock's listing doesn't take as a song is passed over, not waited for.
S5,S6=f'{SYNC}/05 - cover.jpg',f'{SYNC}/06 - Dream.flac'; card_song(S5,listing=False); card_song(S6); m3u(S1,S2,'/etc/passwd',S3,S4,S5,S6); m.poll()
assert m.names()[-1]=='06 - Dream.flac' and len(m.names())==5,m.names(); passed()
# An entry too long to be a path here (cut, it would be waited for forever) is passed over; a long one that
# fits (about 400 bytes: an app's Artist/Album/Title folders) plays and is left in .playing.
LONG,FIT=f'{SYNC}/{"x"*600}.flac',f'{SYNC}/{"y"*120}/{"z"*120}/{"w"*100}.flac'
card_song(FIT); m3u(S1,S2,'/etc/passwd',S3,S4,S5,S6,LONG,FIT); m.poll()
assert m.names()[-1]==FIT.rsplit('/',1)[1] and len(m.names())==6,m.names()
m.word(O['MCL_POS'],5); m.poll(); assert m.files['/tmp/q2-deezer.playing']==f'{FIT}\n'.encode(); passed()
# A playlist longer than M3U_MAX (256 KB) is read that far and a byte on: its last line whose newline wasn't
# read is dropped, not taken as a path, even when what was read of it names a song. One of M3U_MAX bytes
# exactly is whole: its last line plays, newline or not.
CUT=f'{SYNC}/08 - Cut.flac'; card_song(CUT); m3u(S1,S2,'/etc/passwd',S3,S4,S5,S6,LONG,FIT); body=m.files[M3U]
def padded(size,tail):  # body, a # line, then CUT's line, the whole size bytes, then tail
    pad=size-len(body)-2-len(CUT.encode()); return body+b'#'+b'p'*(pad-1)+b'\r\n'+CUT.encode()+tail
m.files[M3U]=padded((256<<10)+1,b'.part\r\n'); m.stats[M3U]+=1; m.poll(); assert len(m.names())==6,m.names()
m.files[M3U]=padded(256<<10,b''); m.stats[M3U]+=1; m.poll(); assert m.names()[-1]=='08 - Cut.flac' and len(m.names())==7,m.names(); passed()
# One missing entry doesn't stall the rest: the app rewrites the lines from the one waited for on (a download
# that failed, a synced file deleted), dropping or replacing it, and the songs after it play.
MISS,S8,REPL,S9=f'{STR}/11 - Gone [7].opus',f'{SYNC}/12 - Eight.flac',f'{STR}/13 - Instead [9].opus',f'{SYNC}/14 - Nine.flac'
card_song(S8); card_song(S9); PASSED=(S1,S2,'/etc/passwd',S3,S4,S5,S6,LONG,FIT,CUT)
m3u(*PASSED,MISS,S8); m.poll(); assert len(m.names())==7,m.names()  # waits for MISS
m3u(*PASSED,S8); m.poll(); assert m.names()[-1]=='12 - Eight.flac' and len(m.names())==8,m.names()
m3u(*PASSED,S8,MISS,S9); m.poll(); assert len(m.names())==8,m.names()
card_song(REPL); m3u(*PASSED,S8,REPL,S9); m.poll()
assert m.names()[-3:]==['12 - Eight.flac','13 - Instead [9].opus','14 - Nine.flac'] and len(m.names())==10,m.names(); passed()
# The user plays that album from the Library (a queue loaded since the session's, its first song the
# playlist's): it is the user's. Nothing joins it, and .playing no longer follows it.
m.call(address=syms['mclLoadPlayList'],args=(m.deque([ra,rc]),1,0xf001,0),gap=0)
m3u(*PASSED,S8,REPL,S9,S4); m.poll()
assert m.names()==['01 - Tears.flac','03 - Corporeal.flac'] and m.files['/tmp/q2-deezer.playing']==f'{FIT}\n'.encode(); passed()
# Another queue: the playlist's session is left. An .m3u off the card (or with ..) is never played.
m.word(syms['mcl_pdeqplaylist'],m.deque([m.song('Other.flac')])); m3u(S1,S2,S3,S4,S6,f'{SYNC}/07.flac'); m.poll(); assert m.names()==['Other.flac']
m.files['/tmp/q2-deezer.play']=bytearray(b'2200 /tmp/evil.m3u\n'); m.files['/tmp/evil.m3u']=bytearray(f'{S1}\n'.encode()); m.poll(); m.advance(0)
m.files['/tmp/q2-deezer.play']=bytearray(f'2300 {STR}/../x.m3u\n'.encode()); m.poll(); m.advance(0); assert len(m.plays)==1; passed()
# A playlist named .M3U in capitals plays too. A long one lists M3U_BATCH (32) folders a poll at most (a song's
# folder, unless the song before it was in the same one), the rest on the polls after, in its order; songs that
# share a folder cost one listing.
def listed(): return len([c for c in m.calls if c[0]=='toolsLoadDirectory'])
M3U=STR+'/Queue.M3U'; many=[f'{SYNC}/x{i:02}/x{i:02} - Song.flac' for i in range(40)]; recs=[card_song(p) for p in many]; m3u(*many)
m.files['/tmp/q2-deezer.play']=bytearray(f'2400 {M3U}\n'.encode()); m.poll(); m.advance(0)  # advance() clears m.calls first
assert len(m.plays)==2 and m.play_names==[p.rsplit('/',1)[1] for p in many[:32]] and listed()==32,(m.play_names,listed())
m.poll(); assert m.names()==[p.rsplit('/',1)[1] for p in many],m.names()
M3U=STR+'/One album.m3u'; one=[f'{SYNC}/x{i:02} - Track.flac' for i in range(40)]; [card_song(p) for p in one]; m3u(*one)
m.files['/tmp/q2-deezer.play']=bytearray(f'2450 {M3U}\n'.encode()); m.poll(); m.advance(0)
assert len(m.plays)==3 and m.play_names==[p.rsplit('/',1)[1] for p in one] and listed()==1,(m.play_names,listed()); passed()
# Only a real .. segment is off the card: a name with an ellipsis plays, in a session named with one too; a
# path through .. is passed over, not waited for.
M3U=STR+'/Hello... queue.m3u'; E=f'{SYNC}... (Live)/01 - Hello... (Live).flac'; card_song(E); m3u(f'{SYNC}/../x.flac',f'{SYNC}/..',E)
m.files['/tmp/q2-deezer.play']=bytearray(f'2500 {M3U}\n'.encode()); m.poll(); m.advance(0)
assert len(m.plays)==4 and m.play_names==['01 - Hello... (Live).flac'],m.play_names; passed()
# A session still waiting for its first song leaves a queue the user starts meanwhile alone: the song that
# lands after it never replaces it, whether it lands before the next poll or once its start is armed.
M3U=STR+'/wait.m3u'; W1,W2=f'{STR}/01 - Late [30].opus',f'{STR}/01 - Later [31].opus'; USER=['01 - Tears.flac','03 - Corporeal.flac']
m3u(W1); m.files['/tmp/q2-deezer.play']=bytearray(f'2600 {M3U}\n'.encode()); m.poll(); m.advance(0); assert len(m.plays)==4
m.call(address=syms['mclLoadPlayList'],args=(m.deque([ra,rc]),0,0xf001,0),gap=0)  # the user's album
card_song(W1); m.poll(); m.advance(0); assert len(m.plays)==4 and m.names()==USER,(m.plays[4:],m.names())
m3u(W2); m.files['/tmp/q2-deezer.play']=bytearray(f'2700 {M3U}\n'.encode()); m.poll(); m.advance(0); assert len(m.plays)==4
card_song(W2); m.poll()  # its start armed
m.call(address=syms['mclLoadPlayList'],args=(m.deque([ra,rc]),0,0xf001,0),gap=0); m.advance(0)
assert len(m.plays)==4 and m.names()==USER,(m.plays[4:],m.names()); passed()
# While a library scan runs (its thread started, not done: library_scanning), no folder is listed, the scan
# dialog's own loop included, as a listing refills tools_pdeq_directory, which the scan fills too: a first
# song waits for its end, a start armed before it began waits too, and later songs join after it; .playing
# still follows the song playing.
M3U=STR+'/scan.m3u'; X1,X2=f'{SYNC}/x1/01 - Scan.flac',f'{SYNC}/x2/02 - Scan.flac'; card_song(X1); m3u(X1)
m.word(O['SCAN_THREAD'],1); m.files['/tmp/q2-deezer.play']=bytearray(f'2800 {M3U}\n'.encode())
m.poll(); assert not listed(); m.advance(0); assert len(m.plays)==4 and not listed()
m.word(O['SCAN_THREAD'],0); m.poll()  # done: its start armed
m.word(O['SCAN_THREAD'],1); m.advance(0); assert len(m.plays)==4 and not listed()  # another began first
m.word(O['SCAN_THREAD'],0); m.poll(); m.advance(0); assert len(m.plays)==5 and m.play_names==['01 - Scan.flac'],m.play_names
card_song(X2); m3u(X1,X2); m.word(O['SCAN_THREAD'],1); m.poll()
assert not listed() and m.names()==['01 - Scan.flac'] and m.files['/tmp/q2-deezer.playing']==f'{X1}\n'.encode(),m.names()
m.word(O['SCAN_THREAD'],0); m.poll(); assert m.names()==['01 - Scan.flac','02 - Scan.flac'],m.names()
m.word(O['SCAN_THREAD'],0); m.word(O['SCAN_DONE'],0); passed()
# Nor while the scan's dialog (Update Library, updatemusic_page; a library request's, updatemusic_dialog, opens
# without the page) is still open once the scan is done: the first song would open Now Playing over it, so it
# waits, an armed start too, and plays once the dialog closes.
for seq,win in ((2850,'updatemusic_page'),(2851,'updatemusic_dialog')):
    n=len(m.plays); m.word(O['SCAN_THREAD'],1); m.word(O['SCAN_DONE'],1); M3U=STR+'/dialog.m3u'; m3u(X1); m.open_pages={win}
    m.files['/tmp/q2-deezer.play']=bytearray(f'{seq} {M3U}\n'.encode()); m.poll(); m.advance(0); assert len(m.plays)==n and not listed(),win
    m.open_pages=set(); m.poll()  # closed: its start armed
    m.open_pages={win}; m.advance(0); assert len(m.plays)==n and not listed(),win  # opened again first
    m.open_pages=set(); m.poll(); m.advance(0); assert len(m.plays)==n+1 and m.play_names==['01 - Scan.flac'],(win,m.play_names)
    m.word(O['SCAN_THREAD'],0); m.word(O['SCAN_DONE'],0)
passed()
# A .play path too long for sm.dir (160 bytes or more) is refused, never cut: a cut path names another (here
# a folder of songs), which would play instead. One that fits plays.
CUTDIR=f'{STR}/{"q"*(159-len(STR)-1)}'; assert len(CUTDIR)==159; m.tree[CUTDIR]=[('01 - Wrong.flac',8)]; m.stats[CUTDIR]=1
card_song(f'{CUTDIR}/01 - Wrong.flac'); m.files['/tmp/q2-deezer.play']=bytearray(f'2900 {CUTDIR}q.m3u\n'.encode())
m.poll(); m.advance(0); m.poll(); m.advance(0); assert len(m.plays)==7,m.play_names
M3U=f'{STR}/{"q"*(159-len(STR)-1-4)}.m3u'; assert len(M3U)==159; m3u(X1)
m.files['/tmp/q2-deezer.play']=bytearray(f'3000 {M3U}\n'.encode()); m.poll(); m.advance(0)
assert len(m.plays)==8 and m.play_names==['01 - Scan.flac'],m.play_names; passed()
# A song that lands while the listing an earlier entry of its folder took is in hand isn't passed over as no song:
# its folder is listed again on the next poll, and it joins.
M3U=STR+'/race.m3u'; R1,R2=f'{STR}/r/01 - Early [40].opus',f'{STR}/r/02 - Late [41].opus'; card_song(R1); r2=card_song(R2,listing=False)
m3u(R1,R2); m.files['/tmp/q2-deezer.play']=bytearray(f'3100 {M3U}\n'.encode()); m.poll(); m.advance(0)
assert len(m.plays)==9 and m.play_names==['01 - Early [40].opus'],m.play_names
m.listings[f'{STR}/r'].append(r2); m.poll(); assert m.names()==['01 - Early [40].opus','02 - Late [41].opus'],m.names(); passed()
# A song playing whose path .playing can't hold (512 bytes or more, added to the queue by hand) leaves it as it was.
m.word(O['MCL_POS'],0); m.poll(); assert m.files['/tmp/q2-deezer.playing']==f'{R1}\n'.encode()
big=m.song('Big.flac'); m.word(big+O['REC_PATH'],m.string(f'{SYNC}/{"b"*600}.flac'))
m.word(syms['mcl_pdeqplaylist'],m.deque([*m.items(m.get(syms['mcl_pdeqplaylist'])),big])); m.word(O['MCL_POS'],2); m.poll()
assert m.files['/tmp/q2-deezer.playing']==f'{R1}\n'.encode(),bytes(m.files['/tmp/q2-deezer.playing'][:40]); passed()
# An album's folder (Organize Files: Artist/Album/07 - Title [id].flac), its row's context "album":
# its songs listed and played in track order, by name, whatever their dates.
ALBUM=SONGS+'/Broadcast/Tender Buttons'
names=('02 - Valerie [5].flac','01 - Tears in the Typing Pool [4].flac','03 - Corporeal [6].flac')
recs=[m.song(n) for n in names]
for r,n,t in zip(recs,names,(300,200,100)):
    m.word(r+O['REC_PATH'],m.string(f'{ALBUM}/{n}')); m.files[f'{ALBUM}/{n}']=bytearray(); m.stats[f'{ALBUM}/{n}']=t
m.found=recs; m.back(); m.answer('ok','refresh','',[('local',ALBUM+'/','Tender Buttons','3 songs','album','')])
m.plays=[]; m.pick(0); songs=m.top
assert m.nodes[songs]['name']=='app_songs' and [l for l in m.labels(songs) if l]==['Tender Buttons','01 - Tears in the Typing Pool','02 - Valerie','03 - Corporeal'],m.labels(songs)
m.click(m.nodes[m.find('scroll_view',songs)]['children'][1])
assert [p[2:4] for p in m.plays]==[(1,0xf001)] and m.play_names==list(sorted(names)),(m.plays,m.play_names)
m.destroy(songs); m.top=m.page; m.advance(2000); m.answer('ok','refresh','',[('local',f'{ALBUM}/{names[0]}','Valerie','Broadcast · on the card','album','')])
m.plays=[]; m.pick(0); assert [p[2:4] for p in m.plays]==[(1,0xf001)] and m.play_names==list(sorted(names)),(m.plays,m.play_names); passed()
# Stop Streaming Services, USB storage and Rockbox stop it as the other apps (it writes to the card).
m.close(); m.files[DZPID]=bytearray(b'7'); m.systems=[]; call_payload(m,'addon_stop')
assert 'kill 7 2>/dev/null || rm -f /tmp/q2-deezer' in m.systems,m.systems; passed()
# Two apps running, each .play left in /tmp (q2-deezer's and q2-subsonic's, kept while each runs): only a change
# to an app's own starts a session, so the newer one plays once and neither takes the queue back at each poll.
card_app(m,'subsonic','name=Subsonic\n'); m.files['/tmp/q2-subsonic']=bytearray(b'4343'); n=len(m.plays)
for t in ('Deezer','Subsonic'): m.click(stream_rows(m)[t]); m.page=m.top; m.close()  # started again: polled
STREAM='/mnt/mmc/.subsonic/stream/1'; m.files['/tmp/q2-subsonic.play']=bytearray(f'2600 {STREAM}'.encode())
stream_songs('01 - Lunch.flac')
for _ in range(4): m.poll(); m.advance(0)
assert len(m.plays)==n+1 and m.play_names==['01 - Lunch.flac'],(len(m.plays),m.play_names)
assert m.files['/tmp/q2-subsonic.playing']==f'{STREAM}/01 - Lunch.flac\n'.encode(); passed()
# URL queues ("urls" in the caps; tidal.c app_urls_play): .play naming the app's own /tmp/q2-<id>.urls, a Q2URLS/1
# queue, plays it at once through stock's Tidal player: stock Tidal records (REC_TYPE 8, +0x38 0xf1), ids
# app:<gen>:<n>, the title as the name (Unknown for none), artist, album and cover URL when given, and REC_PATH ""
# for a URL or the card path for a song on the card; played as a Tidal page plays one (0xf1), from start=. A line
# with no URL is passed over. The session then ends: the queue is stock's.
URLS='/tmp/q2-deezer.urls'
m=DeezerMachine(); m.open(); m.files[DZPID]=bytearray(b'4242'); m.plays=[]
m.files[URLS]=bytearray(('#Q2URLS/1\tstart=1\nhttps://jf/a.flac?ApiKey=k\tOne\tBroadcast\tTender Buttons\thttps://jf/c.jpg\t200\n'
                         '/mnt/mmc/Music/b.flac\tTwo\n\tNo URL\t\t\t\t9\nhttp://jf/c.mp3\t\t\t\t\t\n').encode())
m.files['/tmp/q2-deezer.play']=bytearray(f'3200 {URLS}\n'.encode()); m.poll(); m.advance(0)
assert [p[2:4] for p in m.plays]==[(1,0xf1)] and m.natural==1 and m.get(payload_syms['press_natural'])==0,m.plays
def field(e,k): v=m.get(e+O[k]); return m.text(v) if v else None
urecs=m.play_recs
assert [(field(e,'REC_TIDAL_ID'),field(e,'REC_NAME'),field(e,'REC_TITLE'),field(e,'REC_ARTIST'),field(e,'REC_ALBUM'),
         field(e,'REC_COVER'),field(e,'REC_PATH')) for e in urecs]==[
    ('app:1:0','One','One','Broadcast','Tender Buttons','https://jf/c.jpg',''),
    ('app:1:1','Two','Two',None,None,None,'/mnt/mmc/Music/b.flac'),('app:1:2','Unknown','Unknown',None,None,None,'')],urecs
assert all(m.get(e+O['REC_TYPE'])==8 and m.get(e+0x38)==0xf1 for e in urecs)
m.poll(); m.advance(0); assert len(m.plays)==1; passed()
# Only the app's own queue in /tmp: another app's, or one elsewhere, is never read.
for seq,path in ((3201,'/tmp/q2-subsonic.urls'),(3202,'/tmp/evil.urls')):
    m.files[path]=m.files[URLS]; m.files['/tmp/q2-deezer.play']=bytearray(f'{seq} {path}\n'.encode()); m.poll(); m.advance(0)
assert len(m.plays)==1; passed()
# A track starting (get_tidal_trackurl, ringnav_tidal_track) never takes an app's record to stock's, so Tidal's API
# and its stream thread never see the id. Offline it gives up as stock does; online the player stops and the URL
# goes to stock's player (past tidal_start) on a thread of its own, which then pauses a start that was to stay
# paused and arms Now Playing's online tick (transposition). A later start drops an earlier one still waiting.
for a,n in ((payload_syms['stock_tidaltrack_trampoline'],'stock_tidaltrack'),(payload_syms['stock_tidal_trampoline'],'stock_tidal')):
    m.handlers[a]=n; m.u.hook_add(UC_HOOK_CODE,m.hook,begin=a,end=a)
m.mock('sem_post@GLIBC_2.2'); m.handlers[syms['tidal_playurl']]='tidal_playurl'; NET=syms['networkGetConnectStatus']
tidal_rec=m.song('Tidal'); m.word(tidal_rec+O['REC_TIDAL_ID'],m.string('12345'))
m.word(syms['mcl_pdeqplaylist'],m.deque([*urecs,tidal_rec]))
def track(pos):
    m.word(O['MCL_POS'],pos); m.threads=[]; m.calls=[]
    ret=m.call(address=HOOKS['get_tidal_trackurl'][0],args=(0,0,0,0),gap=0,clear=False)
    return ret,[c[0].split('@')[0] for c in m.calls if c[0] in ('networkGetConnectStatus','one:net','tidal_playurl','mclStop','stock_tidaltrack','sem_post@GLIBC_2.2')]
m.handlers[NET]='networkGetConnectStatus'  # 0: no link
assert track(0)==(0,['networkGetConnectStatus']) and not m.threads
m.handlers[NET]='one:net'; assert track(0)==(1,['one:net','tidal_playurl','mclStop']) and len(m.threads)==1
start,job=m.threads[0]; assert start==payload_syms['app_start']
m.byte(syms['savestartbt'],1); m.byte(syms['transposition'],0); m.calls=[]; m.call(address=start,args=(job,0,0,0),gap=0,clear=False)
assert [m.text(c[1]) for c in m.calls if c[0]=='stock_tidal']==['https://jf/a.flac?ApiKey=k'] and 'mclSetPause' in [c[0] for c in m.calls]
assert m.u.mem_read(syms['savestartbt'],1)[0]==0 and m.u.mem_read(syms['transposition'],1)[0]==1
assert track(0)[0]==1; first=m.threads[0]; assert track(2)[0]==1; m.calls=[]
m.call(address=first[0],args=(first[1],0,0,0),gap=0,clear=False); assert 'stock_tidal' not in [c[0] for c in m.calls]
m.call(address=m.threads[0][0],args=(m.threads[0][1],0,0,0),gap=0,clear=False)
assert [m.text(c[1]) for c in m.calls if c[0]=='stock_tidal']==['http://jf/c.mp3']; passed()
# A song on the card arms the auto-advance flag and returns at once: mclStartPlayer plays its REC_PATH as a local file.
assert track(1)==(1,['tidal_playurl']) and [c[1] for c in m.calls if c[0]=='tidal_playurl']==[1] and not m.threads; passed()
# A Tidal fetch in flight (tidalfurlstart) is stopped as stock does, whichever start this is, so it can't start over this one.
m.handlers[syms['curl_stop_httpget']]='curl_stop_httpget'; m.byte(syms['tidalfurlstart'],1); track(1)
assert 'curl_stop_httpget' in [c[0] for c in m.calls] and m.u.mem_read(syms['tidalfurlstart'],1)[0]==0; passed()
# A start still waiting is dropped when a queue has loaded since (the user's album), and by any later start, a card song's too.
assert track(0)[0]==1; job=m.threads[0]; m.word(payload_syms['playback_loads'],m.get(payload_syms['playback_loads'])+1)
m.calls=[]; m.call(address=job[0],args=(job[1],0,0,0),gap=0,clear=False); assert 'stock_tidal' not in [c[0] for c in m.calls]
assert track(0)[0]==1; job=m.threads[0]; assert track(1)[0]==1
m.calls=[]; m.call(address=job[0],args=(job[1],0,0,0),gap=0,clear=False); assert 'stock_tidal' not in [c[0] for c in m.calls]; passed()
# A queue loaded while the job is inside stock's start: it isn't paused, nor Now Playing's tick armed, over that queue.
assert track(0)[0]==1; job=m.threads[0]; m.handlers[payload_syms['stock_tidal_trampoline']]='stock_tidal_load'
m.byte(syms['savestartbt'],1); m.byte(syms['transposition'],0); m.calls=[]; m.call(address=job[0],args=(job[1],0,0,0),gap=0,clear=False)
assert 'mclSetPause' not in [c[0] for c in m.calls] and m.u.mem_read(syms['savestartbt'],1)[0]==1 and m.u.mem_read(syms['transposition'],1)[0]==0
m.handlers[payload_syms['stock_tidal_trampoline']]='stock_tidal'; m.byte(syms['savestartbt'],0); passed()
# A Tidal track is stock's, as before.
assert track(3)==(0,['stock_tidaltrack','sem_post']) and not m.threads; passed()
# Download All (docs/internals.md#tidal-download-all), on stock's own stream thread from where it has its answer
# (0x487c9c: the URL at 0x1428($sp) and in $s7, the song's id in $s2, its first reply's file in $s4). The thread now
# calls mcl_tidalStartPlayer, so tidal_start, with no URL too (TIDAL_NO_URL). A song to play goes back to the thread's
# own ending (0x487cb4), started only if it has a URL. A song Download All asked for (its row's press, then tidal_poll,
# which hands the id to the thread as get_tidal_trackurl does) starts nothing: the thread goes on at TIDAL_ALL_RET,
# its id's free, with $gp from its frame, the heart the playing song's again, its flag down and its reply file gone.
THREAD_GP=0xa40120; THREAD_RET=0x487cb4; REPLY='/tmp/tidalplayurl_77'
def thread_answer(url,tid):
    stops=[]
    def stop(u,address,size,_): stops.append(address); u.emu_stop()
    hooks=[m.u.hook_add(UC_HOOK_CODE,stop,begin=a,end=a) for a in (THREAD_RET,O['TIDAL_ALL_RET'])]
    sp=0x70008000; m.u.mem_write(sp+0x1428,url.encode()+b'\0'); m.word(sp+0x20,THREAD_GP^0x100)  # the frame's, told apart from the live one
    for r,v in ((UC_MIPS_REG_SP,sp),(UC_MIPS_REG_GP,THREAD_GP),(UC_MIPS_REG_S7,sp+0x1428),(UC_MIPS_REG_S2,m.string(tid)),(UC_MIPS_REG_S4,m.string(REPLY))): m.u.reg_write(r,v)
    m.calls=[]; m.threads=[]; m.u.emu_start(0x487c9c,0,count=3_000_000)
    for h in hooks: m.u.hook_del(h)
    assert len(stops)==1 and m.u.reg_read(UC_MIPS_REG_SP)==sp
    return stops[0],m.u.reg_read(UC_MIPS_REG_GP),[m.text(c[1]) for c in m.calls if c[0]=='stock_tidal']
assert thread_answer('','12345')==(THREAD_RET,THREAD_GP,[]) and not m.threads  # no URL: nothing starts, as stock
assert thread_answer('https://cdn/play','12345')[::2]==(THREAD_RET,['https://cdn/play']) and not m.threads; passed()  # no extension: played, not saved
was_type=m.get(O['MCL_TYPE']); m.word(O['MCL_TYPE'],0xf1); m.handlers[NET]='one:net'; cap=m.alloc(64); FLAG,HEART=syms['tidalfurlstart'],syms['isFav_playing']
def all_row(press): m.call(address=payload_syms['tidal_all'],args=(press,cap,64,0),gap=0,count=2_000_000); return m.text(cap)
assert all_row(0)=='Download Playing Songs' and all_row(1)=='Downloading 1 of 1. Press to stop'  # the app's songs aren't Tidal's
m.byte(FLAG,0); m.byte(HEART,1); m.now+=1000; m.call(address=payload_syms['tidal_poll'],args=(0,0,0,0),gap=0,count=2_000_000)
assert m.text(syms['tidalsongid'])=='12345' and m.u.mem_read(FLAG,1)[0]==1 and 'sem_post@GLIBC_2.2' in [c[0] for c in m.calls]
m.byte(HEART,0)  # the thread's favourites check, of song 12345
assert thread_answer('https://cdn/play','12345')==(O['TIDAL_ALL_RET'],THREAD_GP^0x100,[]) and not m.threads  # not played (nor saved: no extension)
assert m.u.mem_read(FLAG,1)[0]==0 and m.u.mem_read(HEART,1)[0]==1 and REPLY in [m.text(c[1]) for c in m.calls if 'unlink' in c[0]]
assert all_row(1)=='Download Playing Songs'  # a second press ends it, and the next pass says how far it got
m.now+=1000; m.call(address=payload_syms['tidal_poll'],args=(0,0,0,0),gap=0,count=2_000_000)
assert [m.text(c[2]+8) for c in m.calls if 'navigator_to_with_context' in c[0]]==['Downloaded 0 of 1 song']
m.word(O['MCL_TYPE'],was_type); m.byte(HEART,0); passed()
# A queue replaced since has no URL for the old ids: the player stays stopped.
m.files[URLS]=bytearray(b'#Q2URLS/1\nhttps://jf/d.flac\tThree\n'); m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)
assert [p[2:4] for p in m.plays][-1]==(0,0xf1) and field(m.play_recs[0],'REC_TIDAL_ID')=='app:2:0'
assert track(0)==(1,['one:net','tidal_playurl','mclStop']) and not m.threads; passed()
# A queue whose header says now=1 tells its app which song plays (app_urls_at, for addon.c's .now): the n of the
# record at MCL_POS in the latest such 0xf1 queue; none (-1) for an older queue's song, a Tidal track, another
# queue class, or a queue that didn't ask.
NONE=0xffffffff; mtype=m.get(O['MCL_TYPE'])
m.files[URLS]=bytearray(b'#Q2URLS/1\tstart=0\tnow=1\nhttps://jf/d.flac\tThree\nhttps://jf/e.flac\tFour\n')
assert m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)==1
m.word(syms['mcl_pdeqplaylist'],m.deque([*m.play_recs,urecs[0],tidal_rec])); m.word(O['MCL_TYPE'],0xf1)
def now_at(pos): m.word(O['MCL_POS'],pos); return m.call(address=payload_syms['app_urls_at'],args=(0,0,0,0),gap=0)&NONE
assert [now_at(p) for p in range(4)]==[0,1,NONE,NONE]
m.word(O['MCL_TYPE'],0xf001); assert now_at(1)==NONE; m.word(O['MCL_TYPE'],0xf1)
m.files[URLS]=bytearray(b'#Q2URLS/1\nhttps://jf/d.flac\tThree\n'); m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)
m.word(syms['mcl_pdeqplaylist'],m.deque(m.play_recs)); assert now_at(0)==NONE
m.word(O['MCL_TYPE'],mtype); passed()
# Not a queue (no #Q2URLS/1 first), or no song in it: nothing plays.
n=len(m.plays)
for body in (b'https://jf/d.flac\tThree\n',b'#Q2URLS/1\tstart=0\n',b''):
    m.files[URLS]=bytearray(body); assert m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)==0,body
assert len(m.plays)==n; passed()
# A URL or card path of 1024 bytes or more never reaches stock's strcpy into its 0x600 stack buffer (a } counted as the
# five it's expanded to, in place); start= counts the songs kept.
n=len(m.plays); m.files[URLS]=bytearray(('#Q2URLS/1\tstart=1\n'+f'https://jf/{"u"*1024}.flac\tBig\n'+f'/mnt/mmc/{"p"*1024}.flac\tBig\n'
    +f'https://jf/{"}"*300}\tBrace\n'+f'https://jf/{"u"*1012}\tOne\n'+f'/mnt/mmc/{"p"*1014}\tTwo\n').encode())
assert m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)==1
assert m.text(payload_syms['au']+80)==URLS[:-5]+'.lyrics'
assert [p[2:4] for p in m.plays][n:]==[(1,0xf1)] and [field(e,'REC_TITLE') for e in m.play_recs]==['One','Two'],m.play_recs; passed()
# get_onlineid3info's cover request takes an app's REC_COVER as a URL (type 2), a Tidal record's as stock's (4).
m.handlers[syms['player_set_coverinfo']]='player_set_coverinfo'
def cover(r): m.calls=[]; m.call(address=payload_syms['app_coverinfo'],args=(m.string('c'),m.string('n'),4,r),gap=0,clear=False); return [c[3] for c in m.calls if c[0]=='player_set_coverinfo']
assert cover(urecs[0])==[2] and cover(tidal_rec)==[4] and cover(0)==[4]; passed()
# A line's item and heart (its 7th and 8th fields; tidal.c app_fav): the song's start sets stock's isFav_playing, which
# Now Playing's update (0x540c98) draws for a 0xf1 track; a song whose line named no item has none (0). Stock sets
# the flag only when a Tidal page checks its favourites, so a queue loading clears an app song's (app_fav_load).
m.files[URLS]=bytearray(b'#Q2URLS/1\nhttps://jf/e.flac\tFive\t\t\t\t\tid-e\t1\nhttps://jf/f.flac\tSix\n')
assert m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)==1
m.word(syms['mcl_pdeqplaylist'],m.deque(m.play_recs)); m.byte(syms['isFav_playing'],0)
assert track(0)[0]==1 and m.u.mem_read(syms['isFav_playing'],1)[0]==1
assert track(1)[0]==1 and m.u.mem_read(syms['isFav_playing'],1)[0]==0
assert track(0)[0]==1 and m.u.mem_read(syms['isFav_playing'],1)[0]==1
m.call(address=payload_syms['app_fav_load'],args=(0,0,0,0),gap=0); assert m.u.mem_read(syms['isFav_playing'],1)[0]==0; passed()
# A song on the app's own server (127.0.0.1, q2-jellyfin's relay, which adds its token) needs the app running: one
# that ended (its loop's pid file gone) starts as its page starts it, and the song's thread waits for its socket,
# AU_WAKE_MS (5 s) at most, before the URL goes to the player. A running app's song goes at once.
LOCAL='http://127.0.0.1:2317/song/1?q=hi'; m.files[URLS]=bytearray(f'#Q2URLS/1\n{LOCAL}\tLocal\n'.encode())
assert m.call(address=payload_syms['app_urls_play'],args=(m.string(URLS),0,0,0),gap=0)==1
m.word(syms['mcl_pdeqplaylist'],m.deque(m.play_recs)); m.handlers[NET]='one:net'
def woken(running,serve):
    m.files.pop(DZPID,None)
    if running: m.files[DZPID]=bytearray(b'4242')
    m.now+=20000; m.systems=[]; m.serve=serve; assert track(0)[0]==1; job=m.threads[0]
    m.calls=[]; m.call(address=job[0],args=(job[1],0,0,0),gap=0,clear=False,count=20_000_000); names=[c[0].split('@')[0] for c in m.calls]
    return m.systems,names.count('connect'),names.count('usleep'),[m.text(c[1]) for c in m.calls if c[0]=='stock_tidal']
ANSWERS=lambda op,args: ('ok','','',[])
assert woken(False,None)==(['Q2_APP_DIR=/mnt/mmc/.deezer /bin/sh /mnt/mmc/.deezer/run'],50,50,[LOCAL])  # it never answers: the song goes after 5 s
assert woken(False,ANSWERS)==(['Q2_APP_DIR=/mnt/mmc/.deezer /bin/sh /mnt/mmc/.deezer/run'],1,0,[LOCAL])
assert woken(True,ANSWERS)==([],0,0,[LOCAL]); m.serve=None; passed()
# Library update (addon_library.c library_poll): the app's /tmp/q2-<id>.library, "<seq>" then scan and import lines,
# runs stock's Update Library (its dialog, which stops the player: not while one plays, nor while one is paused
# with the screen on), then stock's playlist import (which replaces a same-named playlist) for the listed files
# alone, once no Library list is open under it; each seq once, its result in .library.done.
m=DeezerMachine(); m.open(); windows(m); m.files[DZPID]=bytearray(b'4242'); m.files['/tmp/mmc_add']=bytearray()
m.handlers.pop(syms['mclGetPlayStatus'],None); m.word(0xa55cc4,2); m.files[f'{EXP}/Navidrome - Mix.m3u']=bytearray(b'#EXTM3U\n')
m.loads=[]; m.u.hook_add(UC_HOOK_CODE,lambda u,a,s,x: (m.loads.append((u.reg_read(REGS[0]),len(m.imports))),m.returns(0)),
                         begin=(lc:=int(manifest['patch_symbols']['stock_localclass_trampoline'],16)),end=lc)
m.files[LIB]=bytearray(f'7\nscan\nimport {EXP}/Navidrome - Mix.m3u\n'.encode()); m.poll()
assert not [o for o in m.opened if o[0]=='dialog/updatemusic_dialog'] and DONE not in m.files  # playing: waits
m.word(0xa55cc4,3); m.poll()  # paused, the screen on: waits, so the song keeps its place
assert not [o for o in m.opened if o[0]=='dialog/updatemusic_dialog'] and DONE not in m.files
m.byte(syms['g_backlight_status'],0); m.poll(); m.byte(syms['g_backlight_status'],1)  # the screen off: it goes ahead
assert [o for o in m.opened if o[0]=='dialog/updatemusic_dialog'][-1]==('dialog/updatemusic_dialog',0,0)
m.word(O['SCAN_THREAD'],0x1234); m.word(O['SCAN_DONE'],0); windows(m,'updatemusic_page'); m.poll(); assert not m.imports
m.word(O['SCAN_DONE'],1); windows(m,'playlist_page'); m.poll(); assert not m.imports  # its list is reloaded: waits
windows(m); m.poll(); assert m.imports==[f'{EXP}/Navidrome - Mix.m3u\n'] and m.files[DONE]==b'7 ok\n',(m.imports,m.files.get(DONE))
assert m.loads==[(0xf00b,0)],m.loads  # Playlists' list loaded first: stock's replace looks a name up there alone
assert m.get(payload_syms['libup'])==0; m.poll(); assert len(m.imports)==1; passed()
def scan_starts(page):  # from here on the scan dialog's open starts its thread; a test ends it (SCAN_DONE)
    if page=='dialog/updatemusic_dialog': m.word(O['SCAN_THREAD'],0x1234); m.word(O['SCAN_DONE'],0)
m.on_open=scan_starts
# Import alone: no scan, the player left as it is (paused, the screen on, which holds a scan alone); it too waits
# while one plays.
m.word(0xa55cc4,2); n=len(m.opened); m.files[LIB]=bytearray(f'8\nimport {EXP}/Navidrome - Mix.m3u\n'.encode()); m.poll()
assert len(m.imports)==1; m.word(0xa55cc4,3); m.poll()
assert len(m.opened)==n and len(m.imports)==2 and m.files[DONE]==b'8 ok\n' and m.toasts[-1][3]=='Playlists updated',m.toasts[-1:]; passed()
# Errors, each at once and nothing run: a line it doesn't know, a file outside the folder or not an .m3u, one
# not there, no card.
for seq,body,why in (('9','rescan\n','Unknown request: rescan'),('10','import /mnt/mmc/Music/x.m3u\n','Not a playlist in /mnt/mmc/_explaylist_data: /mnt/mmc/Music/x.m3u'),
                     ('11',f'import {EXP}/../x.m3u\n',f'Not a playlist in /mnt/mmc/_explaylist_data: {EXP}/../x.m3u'),('12',f'import {EXP}/a/b.m3u\n',f'Not a playlist in /mnt/mmc/_explaylist_data: {EXP}/a/b.m3u'),
                     ('13',f'import {EXP}/Gone.m3u\n',f'Not found: {EXP}/Gone.m3u')):
    m.files[LIB]=bytearray(f'{seq}\n{body}'.encode()); m.poll(); assert m.files[DONE]==f'{seq} error {why}\n'.encode(),(seq,m.files[DONE]); passed()
assert len(m.imports)==2; m.import_ret=-2; m.files[LIB]=bytearray(f'14\nimport {EXP}/Navidrome - Mix.m3u\n'.encode()); m.poll()
assert m.files[DONE]==b'14 error No memory card\n'; m.import_ret=1
m.files.pop('/tmp/mmc_add'); m.files[LIB]=bytearray(b'15\nscan\n'); m.poll(); assert m.files[DONE]==b'15 error No memory card\n'; passed()
# Neither the import nor the scan starts while a scan runs or its dialog is open (the user's own Update Local
# Music), so no import races the scan's database writes and no second dialog opens; nor the import under a
# library page whose list it replaces, Home's Albums shortcut (album_page) as well.
m.files['/tmp/mmc_add']=bytearray(); m.word(0xa55cc4,1); m.word(O['SCAN_THREAD'],0x1234); m.word(O['SCAN_DONE'],0)  # stopped
k,n=len(m.imports),len(m.opened); m.files[LIB]=bytearray(f'16\nimport {EXP}/Navidrome - Mix.m3u\n'.encode()); m.poll(); assert len(m.imports)==k
m.word(O['SCAN_DONE'],1); windows(m,'updatemusic_page'); m.poll(); assert len(m.imports)==k  # its OK not pressed yet
windows(m,'album_page'); m.poll(); assert len(m.imports)==k
windows(m); m.poll(); assert len(m.imports)==k+1 and m.files[DONE]==b'16 ok\n',m.files[DONE]
windows(m,'updatemusic_page'); m.files[LIB]=bytearray(b'17\nscan\n'); m.poll(); assert len(m.opened)==n
windows(m); m.poll(); assert len(m.opened)==n+1; m.word(O['SCAN_DONE'],1); m.poll(); assert m.files[DONE]==b'17 ok\n'; passed()
# One check (library_safe) holds the scan and the import alike: a dialog (a toast's or a confirm's own loop polls
# too, and no request starts inside it), a page listing the library (stock's, whose lists the import reloads, and
# Q2 Pod's own, whose records the scan's database rebuild leaves stale), or something playing from any source
# other than the local player: a source app, AirPlay, the Bluetooth receiver.
src=[0]; ss=payload_syms['source_status']
m.u.hook_add(UC_HOOK_CODE,lambda u,a,s,x: src[0] and m.returns(2),begin=ss,end=ss)
def busy(c,on):
    if c=='dialog': windows(m,*['msginfo_dialog']*on)
    elif c=='source': src[0]=on
    elif c=='airplay': m.airplay=2 if on else 0
    elif c=='bt': m.byte(syms['bt__recv_pageflag'],2 if on else 0)
    else: windows(m,*[c]*on)
seq=100
for c in ('dialog','album_page','playlist_page','playlistedit_page','coverflow_page','allmusic_page','artistinfo_page','mostplayed_page',
          'rated_page','longsongs_page','era_page','era_albums_page','source','airplay','bt',
          'albuminfo_page','playerjumpinfo_page'):  # an album's songs (Albums', an artist's, Search's); Album info and Go to Album
    for body in ('scan\n',f'import {EXP}/Navidrome - Mix.m3u\n'):
        seq+=1; k,n=len(m.imports),len(m.opened); busy(c,1); m.files[LIB]=bytearray(f'{seq}\n{body}'.encode()); m.poll(); m.poll()
        assert (len(m.imports),len(m.opened))==(k,n) and not m.files[DONE].startswith(f'{seq} '.encode()),(c,body,m.files[DONE])
        busy(c,0); m.poll(); m.word(O['SCAN_DONE'],1); m.poll()
        assert m.files[DONE]==f'{seq} ok\n'.encode() and (len(m.imports),len(m.opened))==((k,n+1) if body=='scan\n' else (k+1,n)),(c,body,m.files[DONE])
passed()
# A seq alone asks for nothing: ok at once, no import and no toast. A playlist's .M3U in capitals imports.
k,t=len(m.imports),len(m.toasts); m.files[LIB]=bytearray(b'200\n'); m.poll(); assert m.files[DONE]==b'200 ok\n' and len(m.imports)==k and len(m.toasts)==t
m.files[f'{EXP}/Upper.M3U']=bytearray(b'#EXTM3U\n'); m.files[LIB]=bytearray(f'201\nimport {EXP}/Upper.M3U\n'.encode()); m.poll()
assert m.files[DONE]==b'201 ok\n' and m.imports[-1]==f'{EXP}/Upper.M3U\n',(m.files[DONE],m.imports[-1:]); passed()
# demo restarted (Rockbox from Home) keeps /tmp but not libup.taken: a seq .done already answers isn't run again.
tk=payload_syms['libup']+100; assert m.text(tk)=='deezer',m.text(tk)  # taken[0].id, after 100 bytes of libup
for o in range(0,40*64,4): m.word(tk+o,0)  # taken[APPS_MAX], each id[16] and seq[24]
k=len(m.imports); m.poll(); assert len(m.imports)==k and m.files[DONE]==b'201 ok\n' and m.text(tk)=='deezer'; passed()
# A playlist the import couldn't create (stock stops at a create that fails, a database error or the 100
# playlists' cap, and returns as if done) is no ok: Playlists' list, reloaded, must hold each file's name.
m.uncreated={'Navidrome - Mix'}; m.files[LIB]=bytearray(f'18\nimport {EXP}/Navidrome - Mix.m3u\n'.encode()); m.poll()
assert m.files[DONE]==b"18 error Couldn't import Navidrome - Mix\n" and m.toasts[-1][3]=="Couldn't import Navidrome - Mix",(m.files[DONE],m.toasts[-1:])
m.uncreated=set(); passed()
# Several files: each one's name checked on its own line (a dot of a later line isn't its own).
for n in ('Andreas','Gaming Nostalgia','X (Subsonic)'): m.files[f'{EXP}/{n}.m3u']=bytearray(b'#EXTM3U\n')
three=''.join(f'import {EXP}/{n}.m3u\n' for n in ('Andreas','Gaming Nostalgia','X (Subsonic)'))
m.files[LIB]=bytearray(f'19\n{three}'.encode()); m.poll(); assert m.files[DONE]==b'19 ok\n',m.files[DONE]
m.uncreated={'Gaming Nostalgia'}; m.files[LIB]=bytearray(f'20\n{three}'.encode()); m.poll()
assert m.files[DONE]==b"20 error Couldn't import Gaming Nostalgia\n",m.files[DONE]; m.uncreated=set(); passed()
# Its toast (stock's msginfo_dialog, 2 s, which runs a loop of its own that polls again) comes once the result
# is written and while library_poll is busy, so a nested poll runs nothing: each seq once, ok or error.
snaps=[]; m.on_toast=lambda: snaps.append((bytes(m.files.get(DONE,b'')),m.get(payload_syms['libup']+4)))
m.files[LIB]=bytearray(f'21\nimport {EXP}/Andreas.m3u\n'.encode()); m.poll(); assert snaps==[(b'21 ok\n',1)],snaps
m.uncreated={'Andreas'}; m.files[LIB]=bytearray(f'22\nimport {EXP}/Andreas.m3u\n'.encode()); m.poll(); n=len(m.imports)
assert snaps[-1]==(b"22 error Couldn't import Andreas\n",1) and m.toasts[-1][1:]==(1,2000,"Couldn't import Andreas"),(snaps,m.toasts[-1])
m.poll(); m.poll(); assert len(m.imports)==n and len(snaps)==2 and m.get(payload_syms['libup']+4)==0; m.on_toast=None; m.uncreated=set(); passed()
# The import's listing (stock importPlayList's toolsGetDirectoryM3u8 call, patched to addon_m3u_dir): stock's
# whole folder, as its own Import Playlists row has it, unless a card app's request is importing: then only
# the files it named, so the user's own exports there aren't imported over playlists edited since.
from build import M3U_DIR_CALL
recs=[m.song(n) for n in ('Navidrome - Mix.m3u','Mine.m3u')]
for r in recs: m.word(r+O['REC_PATH'],m.string(f'{EXP}/'+m.text(m.get(r+O['REC_NAME']))))
m.m3u_files=recs; m.u.hook_add(UC_HOOK_CODE,lambda u,a,s,x: u.reg_write(UC_MIPS_REG_PC,0x1000000),begin=M3U_DIR_CALL+8,end=M3U_DIR_CALL+8)
def listing(): dq=m.deque([]); m.call(address=M3U_DIR_CALL,args=(m.string(EXP)-0x12e0,dq,0,0),gap=0); return [m.text(m.get(e+O['REC_NAME'])) for e in m.items(dq)]
assert listing()==['Navidrome - Mix.m3u','Mine.m3u']
def only(*paths): return m.string(''.join('i'+p.rsplit('/',1)[1]+'\0' for p in paths))  # libup.only, an empty name last
m.word(payload_syms['libup'],only(f'{EXP}/Navidrome - Mix.m3u')); assert listing()==['Navidrome - Mix.m3u']; m.word(payload_syms['libup'],0); passed()
# add and import (R35's request lines): import replaces a playlist of the same name (the app's own, imported
# before); add imports a name no playlist has yet, else leaves that playlist alone (its file isn't listed for
# stock's import, which never runs when nothing is left, so its rows stay as they are) and reports it, one
# "exists <path>" line after the result. Playlists' list is the one loaded for the import (mocked: set here).
def playlists(*names): m.word(syms['p_deque_playlist'],m.deque([m.song(n) for n in names]))
def imported(): m.word(payload_syms['libup'],only(*m.imports[-1].split('\n')[:-1])); got=listing(); m.word(payload_syms['libup'],0); return got
recs=[m.song(n) for n in ('Mine.m3u','New.m3u','Mix.m3u')]
for r in recs: m.word(r+O['REC_PATH'],m.string(f'{EXP}/'+m.text(m.get(r+O['REC_NAME'])))); m.files[m.text(m.get(r+O['REC_PATH']))]=bytearray(b'#EXTM3U\n')
m.m3u_files=recs
playlists('Mine'); k=len(m.imports); m.files[LIB]=bytearray(f'300\nadd {EXP}/New.m3u\n'.encode()); m.poll()
assert m.files[DONE]==b'300 ok\n' and len(m.imports)==k+1 and imported()==['New.m3u'],(m.files[DONE],m.imports[k:]); passed()
playlists('Mine'); pl=m.get(syms['p_deque_playlist']); k,t=len(m.imports),len(m.toasts)
m.files[LIB]=bytearray(f'301\nadd {EXP}/Mine.m3u\n'.encode()); m.poll()
assert m.files[DONE]==f'301 ok\nexists {EXP}/Mine.m3u\n'.encode() and len(m.imports)==k and len(m.toasts)==t,(m.files[DONE],m.imports[k:])
assert m.get(syms['p_deque_playlist'])==pl and m.names(pl)==['Mine']; passed()
playlists('Mine'); m.files[LIB]=bytearray(f'302\nimport {EXP}/Mine.m3u\n'.encode()); m.poll()
assert m.files[DONE]==b'302 ok\n' and imported()==['Mine.m3u'],m.files[DONE]; passed()
# A mixed request: the scan, then the import's files (an import, an add whose name is new) in one import, the
# add whose name a playlist has left alone and reported; the toast as for any import.
playlists('Mine','Mix'); n,k=len(m.opened),len(m.imports)
m.files[LIB]=bytearray(f'303\nscan\nimport {EXP}/Mix.m3u\nadd {EXP}/New.m3u\nadd {EXP}/Mine.m3u\n'.encode()); m.poll(); m.word(O['SCAN_DONE'],1); m.poll(); m.poll()
assert len(m.opened)==n+1 and len(m.imports)==k+1 and imported()==['New.m3u','Mix.m3u'] and m.toasts[-1][3]=='Playlists updated'
assert m.files[DONE]==f'303 ok\nexists {EXP}/Mine.m3u\n'.encode(),m.files[DONE]; passed()
# The exists lines follow an error too: a file the import couldn't create.
playlists('Mine'); m.uncreated={'New'}; m.files[LIB]=bytearray(f'304\nadd {EXP}/New.m3u\nadd {EXP}/Mine.m3u\n'.encode()); m.poll()
assert m.files[DONE]==f"304 error Couldn't import New\nexists {EXP}/Mine.m3u\n".encode(),m.files[DONE]; m.uncreated=set(); passed()
# A seq is 23 bytes at most: a longer one is answered "<seq> error Seq too long" and never run, its answer written
# once (not every poll), and another long seq gets its own even when they start alike. A seq with no newline after
# it ends at the file's end: a seq alone, ok.
LONG='9'*24; n=len(m.opened); m.files[LIB]=bytearray(f'{LONG}\nscan\n'.encode()); m.poll()
assert m.files[DONE]==f'{LONG} error Seq too long\n'.encode() and len(m.opened)==n,m.files[DONE]
d=m.files[DONE]; m.poll(); assert m.files[DONE] is d
m.files[LIB]=bytearray(f'{LONG}8\nscan\n'.encode()); m.poll(); assert m.files[DONE]==f'{LONG}8 error Seq too long\n'.encode() and len(m.opened)==n
m.files[LIB]=bytearray(('8'*23+'\n').encode()); m.poll(); assert m.files[DONE]==('8'*23+' ok\n').encode(),m.files[DONE]
m.files[LIB]=bytearray(b'305'); m.poll(); assert m.files[DONE]==b'305 ok\n',m.files[DONE]; passed()
# A request holds up to LIB_MAX (32 KB): 200 imports of the longest names (63 bytes, 93-byte paths) run (about
# 20 KB); a longer one is "Request too long", nothing run. A name with an
# ellipsis is a playlist like any other (only a "/" would leave the folder).
many=[f'Playlist {i:03} '+'n'*50 for i in range(200)]
for x in many: m.files[f'{EXP}/{x}.m3u']=bytearray(b'#EXTM3U\n')
body=''.join(f'import {EXP}/{x}.m3u\n' for x in many); m.files[LIB]=bytearray(f'306\n{body}'.encode()); m.poll()
assert len(f'{EXP}/{many[0]}.m3u')==93 and len(body)>20000 and m.files[DONE]==b'306 ok\n' and m.imports[-1]==body.replace('import ',''),m.files[DONE]
k=len(m.imports); m.files[LIB]=bytearray(b'307\n'+b'scan\n'*7000); m.poll(); assert m.files[DONE]==b'307 error Request too long\n' and len(m.imports)==k
m.files[f'{EXP}/Hello... (Live).m3u']=bytearray(b'#EXTM3U\n'); m.files[LIB]=bytearray(f'308\nimport {EXP}/Hello... (Live).m3u\n'.encode()); m.poll()
assert m.files[DONE]==b'308 ok\n' and m.imports[-1]==f'{EXP}/Hello... (Live).m3u\n',m.files[DONE]; passed()
# A full /tmp (a write that comes up short, or a close that fails, as a buffered write's flush does): the answer
# is renamed only whole, else its exists lines could be cut off and the app would take a user's same-named playlist
# for its own. The temp goes and "<seq> error Couldn't write the answer" is published the same way; if that can't
# be written either, nothing is published (the old answer stays).
TMP='/tmp/q2-library.tmp'; cut=b"error Couldn't write the answer\n"
for seq,cap,closes,want in (('309',40,0,cut),('310',1000,1,cut),('311',10,0,None),('312',1000,2,None)):
    playlists('Mine'); old=bytes(m.files[DONE]); m.write_cap,m.close_fails=cap,closes
    m.files[LIB]=bytearray(f'{seq}\nadd {EXP}/New.m3u\nadd {EXP}/Mine.m3u\n'.encode()); m.poll()
    assert m.files[DONE]==(f'{seq} '.encode()+want if want else old) and TMP not in m.files,(seq,m.files[DONE],TMP in m.files)
m.write_cap,m.close_fails=None,0; m.word(O['SCAN_THREAD'],0); m.word(O['SCAN_DONE'],0); passed()  # no scan left running
# library_poll runs once each addon_poll pass for every app on the card, launched or not: an app that exits right
# after its sync (no pid file for ADDON_START_MS: poll_one lets it go and polls it no more) still has its request run.
m=lib_machine(); m.poll(11000); assert DZPID not in m.files
m.files[LIB]=bytearray(f'400\nimport {EXP}/Mix.m3u\n'.encode()); m.poll()
assert m.files.get(DONE)==b'400 ok\n' and m.imports==[f'{EXP}/Mix.m3u\n'],(m.files.get(DONE),m.imports); passed()

# Run both stock's importer and its parser. Even the failed files leave a song in the deque.
# Reloading the playlist headers clears that same deque, so the good file must add its song first.
class ImportMachine(QueueMachine):
    def __init__(self):
        super().__init__()
        self.handlers.pop(syms['importPlayList'])
        self.mock('strcpy@GLIBC_2.0')
        # Stock's lazy-bound malloc and free while parsing song paths.
        self.word(0xa3f74c,0x1000014); self.handlers[0x1000014]='import:malloc'
        self.word(0xa3f8d4,0x1000010); self.handlers[0x1000010]='import:free'
        self.mock('fopen@GLIBC_2.2','fclose@GLIBC_2.2','fread@GLIBC_2.0','feof@GLIBC_2.0','fgets@GLIBC_2.0',
                  'ferror@GLIBC_2.0','system@GLIBC_2.0','access@GLIBC_2.0',prefix='import:')
        self.mock('toolsCheckMount','checkPlayListByName','deletePlaylist','deleteAllMusicByPlaylist',
                  'createPlayListItem','checkPlayListExist','getPlayListMaxId','get_songid3_info','addPlayList',
                  prefix='import:')
        self.handlers[payload_syms['stock_m3u_parse_trampoline']]='import:parse'
        self.handlers[payload_syms['ringnav_localclass']]='import:reload'
        self.word(syms['p_deque_playlist'],self.deque([]))
        self.m3u_files=[self.song(n) for n in ('Broken','Close','Convert','Good','Clear','Full','Later')]
        for r in self.m3u_files: self.word(r+O['REC_PATH'],self.string(self.text(self.get(r+O['REC_PATH']))+'.m3u'))
        self.steps=[]
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        if not name.startswith('import:'): return super().hook(u,address,size,unused)
        name=name[7:].split('@')[0]; a,b=[u.reg_read(r) for r in REGS[:2]]
        rows=self.items(self.get(syms['tools_pdeq_directory']))
        ret=0
        if name=='toolsCheckMount': ret=1
        elif name=='parse':
            self.current=self.text(a).split('/')[-1].removesuffix('.m3u'); self.steps.append(('parse',self.current))
            self.lines=0
            self.line=b'#EXTM3U\n' if self.current=='Clear' else b'/mnt/mmc/track.flac\n'
            return  # run stock's parser through the patched file calls
        elif name=='malloc': ret=self.alloc(a)
        elif name=='fopen': ret=1
        elif name=='fread':  # four-byte encoding probe
            u.mem_write(a,b'\xff\xfe#\x00' if self.current=='Convert' else b'\xef\xbb\xbf'+self.line[:1])
            ret=1
        elif name=='system':
            assert self.current=='Convert' and self.text(a).startswith('iconv ')
            ret=256  # conversion wrote one line before failing
        elif name=='fgets':
            self.lines+=1
            assert self.lines<=2
            if self.lines==1:
                u.mem_write(a,b'\xef\xbb\xbf'+self.line+b'\0'); ret=a
        elif name=='feof': ret=self.lines==2 and self.current!='Broken'
        elif name=='ferror': ret=self.lines==2 and self.current=='Broken'
        elif name=='fclose': ret=-1 if self.lines and self.current=='Close' else 0
        elif name=='checkPlayListByName': ret=-1 if self.text(a)=='Full' else 4
        elif name in ('deletePlaylist','deleteAllMusicByPlaylist'):
            assert a==4; self.steps.append((name,self.current))
        elif name=='createPlayListItem':
            assert self.text(b)==self.current; self.steps.append(('create',self.current))
            ret=-1 if self.current=='Full' else 7
        elif name=='addPlayList':
            assert self.get(a+O['REC_DISC'])==7; self.steps.append(('add',self.current))
        elif name=='reload':
            assert a==0xf00b and len(rows)==int(self.current!='Clear'),(self.current,len(rows))
            rows.clear(); self.steps.append(('reload',self.current))
        self.returns(ret,clobber=True)

im=ImportMachine()
assert im.call(address=syms['importPlayList'],gap=0)==1
assert im.steps==[(step,n) for n,steps in [('Broken','parse reload'),('Close','parse reload'),('Convert','parse reload'),
    ('Good','parse deletePlaylist deleteAllMusicByPlaylist create add reload'),
    ('Clear','parse deletePlaylist deleteAllMusicByPlaylist create reload'),
    ('Full','parse create reload')] for step in steps.split()],im.steps
passed()
