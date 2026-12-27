"""An album's tracks in order, Playlist Covers, ratings and their card copy, and Era."""
from q2emu import *
STOP=0xa56168  # toolsStopUpdateMusic's flag

# Classic's step is a follow of the goal, its ms the time constant. The easing is what stock's animator calls
# (widget_animator_time_elapse: k in $f12, the share back in $f0). A tick moves the goal, carries the speed, and
# the run still ends through home_done on ANIM_X_TO.
def follow_to(m,w,ms):  # the animator ms into its run, the offset as stock's update writes it: whole px, truncated
    a,origin,goal,T=slide(m,w)
    m.word(a+O['ANIM_ELAPSED'],ms); m.word(w+O['SLIDE_OFFSET'],int(origin+(goal-origin)*follow_share(m,ms/T)))
    return signed(m.get(w+O['SLIDE_OFFSET']))
def follow_speed(m,w,ms):  # px a ms, at ms into the run
    a,origin,goal,T=slide(m,w)
    return (goal-origin)*(follow_share(m,(ms+1)/T)-follow_share(m,ms/T))
m=classic_light_new(CoverflowMachine,albums=9); m.open(); w=m.slide; index=m.get(w+O['SLIDE_INDEX'])
assert m.call(gap=1000)==11
a,origin,goal,T=slide(m,w); stride=-goal
assert origin==0 and stride>0 and m.get(a+O['ANIM_EASING'])==payload_syms['coverflow_follow']
assert 6*81<=T<=8*81  # within a px of the goal: about 7 time constants
for ms,want in ((81,.2642),(162,.5940),(243,.8009),(405,.9596)): assert abs(follow_share(m,ms/T)-want)<.002
assert follow_share(m,1.0)==1.0 and follow_share(m,0.0)==0.0
at=follow_to(m,w,100); speed=follow_speed(m,w,100)
assert m.call(gap=0)==11  # a tick mid-step: the goal moves one album, from the live offset, the speed goes on
a2,origin,goal,T2=slide(m,w)
assert a2==a and origin==at and goal==-2*stride and T2>T*.9 and m.get(a+O['ANIM_ELAPSED'])==0
assert abs(follow_speed(m,w,0)-speed)<.05 and signed(m.get(a+O['ANIM_X_TO']))==-2*stride
m.advance(T2); assert not m.slides and m.get(w+O['SLIDE_ANIMATOR'])==0 and m.get(w+O['SLIDE_OFFSET'])==0
assert m.get(w+O['SLIDE_INDEX'])==(index+2)%9; passed()
# A tick on a touch's glide starts the follow from rest: that speed isn't the follow's to read. The glide itself
# keeps its own easing; a ms of 0 stays the immediate move.
m=classic_light_new(CoverflowMachine,albums=9); m.open(); w=m.slide
cubic=m.call(address=syms['easing_get'],args=(O['EASE_CUBIC_OUT'],0,0,0),gap=0)
assert m.call(gap=1000)==11; a=m.get(w+O['SLIDE_ANIMATOR'])
assert m.call(address=payload_syms['carousel_glide'],args=(w,0,300,O['EASE_CUBIC_OUT']),gap=0)==1 and m.get(a+O['ANIM_EASING'])==cubic and m.get(a+O['ANIM_DURATION'])==300
m.word(a+O['ANIM_ELAPSED'],100); m.word(w+O['SLIDE_OFFSET'],-40)
assert m.call(gap=0)==11 and m.get(a+O['ANIM_EASING'])==payload_syms['coverflow_follow'] and abs(follow_speed(m,w,0))<.02; passed()
# Coverflow owns both halves of a wheel tick: the stock press filter runs, then stops before
# native focus navigation can move the Artists list underneath; release still moves the covers.
m=CoverflowMachine(albums=3)
for page,want in (('localclass_page',0),('coverflow_page',11)):
    if page=='coverflow_page': m.open()
    else: m.top=m.node('window',page)
    for key in (O['KEY_PREV'],O['KEY_NEXT'],O['KEY_CENTER']):
        ret=m.call(key,address=HOOKS['on_wm_keydown_before_fun'][0],
                   event_type=O['EVT_KEY_DOWN_BEFORE'],gap=0)
        assert ret==(want if key!=O['KEY_CENTER'] else 0)
        assert any(c[0]=='reset_poweroptions_timer' for c in m.calls)
assert m.call()==11; m.advance(300); assert m.get(m.slide+O['SLIDE_INDEX'])==1; passed()

# Native delivery also reaches the old focused widget after the before-filter. Stop every
# wheel-key phase at the covered page/child, before its handler or native vtable can navigate.
m=CoverflowMachine(); under=m.node('window','artistinfo_page'); row=m.node('list_item')
m.word(row+O['W_PARENT'],under); m.word(under+O['W_PARENT'],m.wm); m.open()
m.word(m.page+O['W_PARENT'],m.wm)
for typ in (O['EVT_KEY_DOWN'],0x111,O['EVT_KEY_DOWN_BEFORE'],O['EVT_KEY_UP'],O['EVT_KEY_UP_BEFORE']):
    for target in (under,row):
        for key in (O['KEY_PREV'],O['KEY_NEXT']):
            assert m.call(key,address=HOOKS['widget_dispatch'][0],args=(target,m.event,0,0),event_type=typ,gap=0)==11
            assert not m.dispatched()
for target in (m.page,m.slide,m.wm):
    assert m.call(address=HOOKS['widget_dispatch'][0],args=(target,m.event,0,0),event_type=O['EVT_KEY_DOWN'],gap=0)==0
    assert m.dispatched()
for key in (O['KEY_CENTER'],O['KEY_RETURN']):
    assert m.call(key,address=HOOKS['widget_dispatch'][0],args=(row,m.event,0,0),event_type=O['EVT_KEY_UP'],gap=0)==0
    assert m.dispatched()
# Execute stock's dispatch-then-vtable keydown helper (0x676ba8), with the native navigation
# callback replaced by a recorded service; STOP must prevent it from running at all.
m.handlers[0x67eed4]='reset_poweroptions_timer'
assert m.call(address=0x676ba8,args=(row,m.event,0,0),event_type=O['EVT_KEY_DOWN'],gap=0)==11
assert not m.dispatched() and not any(c[0]=='reset_poweroptions_timer' for c in m.calls)
m.top=under
assert m.call(address=0x676ba8,args=(row,m.event,0,0),event_type=O['EVT_KEY_DOWN'],gap=0)==0
assert m.dispatched() and any(c[0]=='reset_poweroptions_timer' for c in m.calls)
# The artist page on top: the Artists list under it gets no wheel key either.
artists=m.node('window','localclass_page'); m.word(artists+O['W_PARENT'],m.wm)
low=m.node('list_item'); m.word(low+O['W_PARENT'],artists)
for key in (O['KEY_PREV'],O['KEY_NEXT']):
    assert m.call(key,address=HOOKS['widget_dispatch'][0],args=(low,m.event,0,0),event_type=O['EVT_KEY_DOWN'],gap=0)==11
    assert not m.dispatched()
passed()

# Ticks (the covers' wheel when the thumb isn't on): slow steps stay precise. Continuous 50ms ticks cross Coverflow's 700ms threshold and jump groups.
m=CoverflowMachine(albums=19)
for r,name in zip(m.albums,['A1','A2','A3','D1','D2','D3']+[f'G{i}' for i in range(1,12)]+['Z1','Z2']): m.word(r+O['REC_ALBUM'],m.string(name))
m.open()
stride=m.call(address=syms['slide_menu_item_width'],args=(m.slide,0,0,0),gap=0)+m.get(m.slide+O['SLIDE_SPACER'])
for _ in range(14): assert m.call(gap=50)==11
assert m.get(m.slide+O['SLIDE_INDEX'])==0 and slide(m,m.slide)[2]==-14*stride
assert m.call(gap=50)==11
assert slide(m,m.slide)[2]==-17*stride  # intended index 14 jumps to Z at 17
m.paint(m.slide,gap=0); assert any(t['text']=='Z' for t in m.letters)
a=slide(m,m.slide)[0]
m.advance(400); assert m.get(m.slide+O['SLIDE_INDEX'])==17
m.paint(m.slide,gap=0); assert not any(t['text']=='Z' for t in m.letters)
assert m.call(O['KEY_PREV'],gap=50)==11  # reversal resets sustained scrolling
m.advance(200); assert m.get(m.slide+O['SLIDE_INDEX'])==16; passed()
# A reversal while moving reuses the animator and returns to the adjacent live cover.
m=CoverflowMachine(albums=10); m.open(); m.call(gap=0); m.call(gap=20)
a=slide(m,m.slide)[0]; assert m.call(O['KEY_PREV'],gap=20)==11 and slide(m,m.slide)[0]==a
m.advance(300); assert m.get(m.slide+O['SLIDE_INDEX'])==0; passed()
# Single stops through the wrap and back, even with a sustained run: the library has no cards after
# its albums (its Sort and Refresh are Display settings' rows).
m=CoverflowMachine(albums=3); m.open()
for expected in (1,2,0):
    assert m.call(gap=50)==11; m.advance(200)
    assert m.get(m.slide+O['SLIDE_INDEX'])==expected
for expected in (2,1,0):
    assert m.call(O['KEY_PREV'],gap=50)==11; m.advance(200)
    assert m.get(m.slide+O['SLIDE_INDEX'])==expected
passed()

# The Home row is index 2 of eight; its click opens coverflow_page with every album as a cover
# and nothing after them, the wheel steps the stock slide_menu and centre confirms the cover.
m=CoverflowMachine(); page=m.open()
assert m.nodes[page]['name']=='coverflow_page' and m.slide and not m.threads
covers=m.nodes[m.slide]['children']; assert len(covers)==3
assert all(m.nodes[c]['image'].startswith('file:///mnt/mmc/.coverflow/') for c in covers)
assert 'Album 0' in m.texts(); passed()
m.press(3); assert m.hold()==11 and m.nodes[m.title]['text']=='Album 0'
f,ctx=m.handler(m.back,O['EVT_CLICK']); m.call(O['KEY_RETURN'],address=f,args=(ctx,m.event,0,0),gap=0)
assert m.top==page and m.release()==0; passed()
# Covers step like Home: fast ticks retarget one animator, never stock next/previous, whose
# scroll_to orphans the running animator.
assert m.call(gap=0)==11; a,_,to,dur=slide(m,m.slide); assert to<0 and dur==200
assert m.call(gap=20)==11 and slide(m,m.slide)[0]==a and slide(m,m.slide)[2:]==(2*to,120)
m.advance(300); assert m.get(m.slide+O['SLIDE_INDEX'])==2 and not m.slides and not m.get(m.slide+O['SLIDE_OFFSET'])
assert m.call(O['KEY_PREV'],gap=20)==11 and slide(m,m.slide)[2]==-to; m.advance(300)
assert m.get(m.slide+O['SLIDE_INDEX'])==1 and not m.slides
assert not any(c[0].startswith('slide_menu_scroll_to_') for c in m.calls)
m.clicks=[]; m.word(m.slide+O['SLIDE_INDEX'],1); assert m.confirm()==11 and m.clicks==[covers[1]]; passed()
m.clicks=[]; assert Machine.release(m)==11 and Machine.release(m,100)==0 and m.screens==[0] and not m.clicks; passed()
# The cover's click queries its tracks (staging restored) and lists them; a track hands playing_page
# our deque with its index as an album queue (class 0xff10, mode 2) and the album for stock resume;
# a missing file refuses.
m.byte(syms['g_backlight_status'],1); f,ctx=m.handler(covers[1],O['EVT_CLICK'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0; m.advance(0)
assert m.query[:2]==('getMusicByAlbum','Album 1') and m.names(m.get(syms['tools_pdeq_directory']))==['staged']
rows=[w for w in m.nodes if m.nodes[w]['type']=='list_item' and m.alive(w)]; assert len(rows)==2
assert not m.nodes[m.get(m.slide+O['W_PARENT'])]['visible']
f,ctx=m.handler(rows[1],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert len(m.plays)==1 and m.plays[0][0]=='playing_page' and m.plays[0][2:]==(1,0xff10,2)
assert m.text(syms['g_memory_info']+0x611)=='Album 1' and m.u.mem_read(syms['g_memory_info']+0x60d,1)==b'\0'
dq=m.plays[-1][1]&0xffffffff; assert m.names(dq)==['T1','T2']; passed()
m.missing=True; m.call(address=f,args=(ctx,m.event,0,0),gap=0); assert len(m.plays)==1 and 'Storage unavailable' in m.texts(); passed()
# Return: tracks -> covers on the same album, covers -> Home.
assert m.key()==11 and m.nodes[m.get(m.slide+O['W_PARENT'])]['visible'] and m.get(m.slide+O['SLIDE_INDEX'])==1 and not m.homes
assert m.key(O['KEY_NEXT'])==0 and m.key()==11 and m.homes==1; passed()
# The album list outlives the page: a reopen queries nothing until one of the songtable writers runs.
m=CoverflowMachine(); m.open(); m.close(); m.calls=[]
m.open(); assert not m.queried() and len(m.nodes[m.slide]['children'])==3; m.close(); passed()
for writer in WRITERS:
    m.rescan(writer); m.calls=[]; m.open(); assert m.queried()==1; m.close()
    m.calls=[]; m.open(); assert not m.queried(); m.close(); passed()
# Update Library while the dialog's count reads songtable on its own connection: stock's
# scanAllMusicFile and toolsInitDatabase run on a real SQLite file. The scan's thread waits for the
# count, so the drop commits and the scan runs. Back ends the wait and the scan, and so does no card: no drop is tried.
with tempfile.TemporaryDirectory() as directory:
    path=str(pathlib.Path(directory)/'database.db'); disk=sqlite3.connect(path)
    disk.execute('create table songtable(id INTEGER PRIMARY KEY AUTOINCREMENT,filename)')
    disk.executemany('insert into songtable(filename) values(?)',[(f'{i}.flac',) for i in range(1000)]); disk.commit(); disk.close()
    for back,card in ((1,1),(0,0),(0,1)):
        m=classic_light_new(ScanLockMachine,path=path); m.scans_card(card); msg_win(m,'Updating No.0'); assert len(m.threads)==1  # Classic's msg_count, its thread not yet run
        m.reading=sqlite3.connect(path,timeout=0).execute('select id from songtable'); m.reading.fetchone()  # its read lock
        m.byte(STOP,back)  # toolsStopUpdateMusic's flag
        m.call(address=HOOKS['scanAllMusicFile'][0],args=(m.string('/mnt/mmc'),1,0,0),gap=0); m.reading.close()
        ran=[c[0] for c in m.calls if c[0].startswith('tools') or c[0]=='usleep']
        assert ran==([] if back else ['usleep','toolsClearDbCount','toolsLoadAllFile','toolsUpdateDbTable'][:4 if card else 1]),(ran,m.sqls)
        scanned=card and not back; assert any('drop' in s.lower() for s in m.sqls)==scanned and bool(m.sqls)==(not back),m.sqls  # the count's own reads
        assert m.db.execute('select count(*) from songtable').fetchone()[0]==(0 if scanned else 1000); m.db.close()  # kept, or made again
passed()
# Albums without art start the thread behind a progress screen; destroy joins it and drops the poll.
m=CoverflowMachine(cached=False); page=m.open()
assert len(m.threads)==1 and m.timers and any((t or '').startswith('Preparing artwork') for t in m.texts()) and 'Cancel' in m.texts()
f,ctx=m.handler(page,O['EVT_DESTROY']); m.freed=0; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert m.joins==[77] and not m.timers and m.freed==4; passed()  # three job paths and the job array
# An open lists the cover folder once and asks for no album's file: with the dentry cache cold, exFAT
# scans the folder for each name looked up. An album is built when its "<key>.jpg" (a cover or a
# "no art" marker) isn't listed: a .tmp, the folder's own files and a gone album's cover don't
# count, nor does a name spelt in upper case or an album's .half; the folder is made before it is
# listed, so a fresh one lists empty; the list is freed. Also once the list has grown; with no memory
# for the list, or no folder to read, nothing is built and the page opens.
unbuilt=[f'/mnt/mmc/a{i}.flac' for i in (1,3,4)]
m,built=cover_open(lambda n:['.','..',n[0],'album',n[2],n[3]+'.tmp','building','0badf00d.jpg',n[1]+'.half',n[4][:8].upper()+'.jpg'])
assert m.cover_names[4][:8]!=m.cover_names[4][:8].upper()  # a4's key has a hex letter, so its upper-case name differs
assert built==unbuilt and len(m.threads)==1 and not [c for c in m.calls if c[0]=='access']
assert [m.text(c[1]) for c in m.calls if c[0]=='opendir@GLIBC_2.0']==['/mnt/mmc/.coverflow']
k=[(c[0],m.text(c[1])) for c in m.calls if c[0] in ('mkdir','opendir@GLIBC_2.0')]
assert k.index(('mkdir','/mnt/mmc/.coverflow'))<k.index(('opendir@GLIBC_2.0','/mnt/mmc/.coverflow'))
assert ('calloc',1024,4) in [c[:3] for c in m.calls] and 4096 not in m.live.values(); passed()  # the keys, freed
m,built=cover_open(None); assert not built and not m.threads and m.nodes[m.page]['name']=='coverflow_page'; passed()
gone=[f'{k:08x}.jpg' for k in range(1,1100)]  # enough that the list grows
m,built=cover_open(lambda n:gone+[n[0],n[2]],budget=5_000_000); assert built==unbuilt and m.resized; passed()
m,built=cover_open(lambda n:gone+[n[0],n[2]],budget=5_000_000,fail_realloc=True)
assert not built and not m.threads and m.nodes[m.page]['name']=='coverflow_page'; passed()
# Tracks list and play in album order (disc, track, then path, then CUE start), named without
# their file's extension; a CUE title keeps its dot.
def track(m,name,path,disc=0,no=0,cue=0):
    r=m.song(name); m.word(r+O['REC_PATH'],m.string(path))
    for k,v in (('REC_DISC',disc),('REC_TRACK',no),('REC_CUE_START',cue)): m.word(r+O[k],v)
    return r
for found,want in (((('b.mp3','/p/b.mp3',2,1),('a.mp3','/p/a.mp3',1,2),('c.mp3','/p/c.mp3',1,1)),['c','a','b']),
                   ((('Mr. Blue','/p/img.flac',0,0,300),('Intro','/p/img.flac'),('01 x.flac','/p/01 x.flac')),['01 x','Intro','Mr. Blue'])):
    m=CoverflowMachine(); m.found=[track(m,*t) for t in found]; m.open(); view=m.tracks()
    assert [m.nodes[m.nodes[i]['children'][0]].get('text') for i in m.nodes[view]['children']]==want
    assert all(m.nodes[m.nodes[i]['children'][0]]['style']=='s_scrlabel_white20c' for i in m.nodes[view]['children'])
    body=next(n for n in m.nodes.values() if m.find('list_view') in n.get('children',())); assert m.nodes[body['children'][0]]['style:normal:font_size']==O['CF_NAME_PX']
    f,ctx=m.handler(m.nodes[view]['children'][0],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert [n.rsplit('.',1)[0] if n.endswith(('.mp3','.flac')) else n for n in m.names(m.plays[-1][1]&0xffffffff)]==want; passed()

# Album holds use the live carousel before tracks have ever been opened, and the same ordering.
for action,want in ((0,['A','early','late','B','C']),(1,['A','B','C','early','late'])):
    m=CoverflowMachine(); m.found=[track(m,'late','/p/z',2,1),track(m,'early','/p/a',1,2)]
    m.open(); m.word(m.slide+O['SLIDE_INDEX'],2)
    m.press(100); assert m.hold()==11 and m.release()==0
    assert m.nodes[m.title]['text']=='Album 2' and m.labels()==[*COVER_ALBUM,'Add to Playlist','Go to Artist','Random Album','Sort: Album']
    assert m.hold()==0
    m.pick(action); m.pick(action); m.advance(0); blink_out(m)
    assert m.names()==want and not m.playback() and not m.plays and m.top==m.page
    assert m.query[:2]==('getMusicByAlbum','Album 2') and m.names(m.get(syms['tools_pdeq_directory']))==['staged']; passed()
m=CoverflowMachine(); m.open(); assert len(m.nodes[m.slide]['children'])==3; passed()  # no Sort or Refresh card to hold
m.word(m.slide+O['SLIDE_INDEX'],1); m.press(100); assert m.hold()==11 and m.release()==0
m.pick(m.labels().index('Random Album')); m.advance(0)
assert m.get(m.slide+O['SLIDE_INDEX']) in (0,2) and m.top==m.page and m.names()==['A','B','C'] and not m.plays; passed()
for kwargs in ({'albums':0},{'cached':False}):
    m=CoverflowMachine(**kwargs); m.open(); m.press(100); assert m.hold()==0; passed()
for invalidate in ('selection','closed','tracks'):
    m=CoverflowMachine(); m.open(); m.press(100); assert m.hold()==11; m.release()
    if invalidate=='selection': m.word(m.slide+O['SLIDE_INDEX'],1)
    elif invalidate=='closed': m.close()
    else: m.tracks(1)
    m.pick(0); m.advance(0)
    assert m.names()==['A','B','C'] and m.toasts[-1][3]=='Queue unchanged'; passed()
m=CoverflowMachine(); m.open(); m.tracks(2); m.key(); m.word(m.slide+O['SLIDE_INDEX'],1)
assert m.run(2) is None and m.plays[-1][2] in (0,1) and m.plays[-1][3:]==(0xf001,2) and m.play_names==['T1','T2']; passed()
# A Library Albums row queues its own album alone, as a cover does: getMusicByAlbum finds every
# album of the name, here T1 in another folder.
m=CoverflowMachine(page='album_page',cls=O['CLASS_ALBUMS'],pos=2); m.word(m.found[0]+O['REC_PATH'],m.string('/q/T1'))
assert m.run(1) is None and m.names()==['A','B','C','T2'] and m.query[:3]==('getMusicByAlbum','Album',None)
assert m.names(m.get(syms['tools_pdeq_directory']))==['staged'] and m.pool()==[0,1,2,3]; passed()

# Go to artist uses the album record directly; an absent artist omits that action.
m=CoverflowMachine(); m.open(); m.run(6)
assert m.opened[-1][:2]==('localmusic/artistinfo_page',O['CLASS_ALBUMS']); passed()
m=CoverflowMachine(); m.word(m.albums[0]+O['REC_ARTIST'],0); m.open(); m.press(100); assert m.hold()==11
assert m.labels()==[*COVER_ALBUM,'Add to Playlist','Random Album','Sort: Album']; passed()
# Closing the source before the deferred open never creates a dialog.
m=CoverflowMachine(); m.open(); m.press(100)
assert m.call(O['KEY_PLAY'],address=syms['on_wm_keylong_fun'],event_type=O['EVT_KEY_LONG'],gap=0)==11
m.close(); m.advance(0); assert not any(p[0]=='dialog/sortselect_dialog' for p in m.opened); passed()

# Hold Play/Pause on a playlist's cover (queue_menu.c qm_hold): the list's own menu (playlist_hold), New Playlist, then
# under Classic Select Playlists…, then Import Playlists. The playlist is found in the live list by its cd_num, as New, Rename and Delete
# read that list again under the covers after they copied it: More… opens the More page at its index there, and a
# playlist gone from it holds nothing.
PL_COVER_MENU=['Play Next','Add to Queue','Shuffle','Repair Playlist','More…','New Playlist','Select Playlists…','Import Playlists']
for theme in (None,'1','2'):
    if theme: CONFIG.update(THEME=theme)
    try: m=PlaylistCoverMachine()
    finally: CONFIG.pop('THEME',None)
    if theme=='1': classic_light_boot(m)  # its set, as the first load picks it
    m.word(m.slide+O['SLIDE_INDEX'],1); m.press(100); assert m.hold()==11 and m.release()==0
    want=[r for r in PL_COVER_MENU if theme=='1' or r!='Select Playlists…']
    assert m.labels()==want and m.nodes[m.title]['text']=='List 1',(theme,m.labels()); passed()
m=PlaylistCoverMachine(); m.word(syms['p_deque_playlist'],m.deque(m.lists[::-1]))  # read again, reordered
m.press(100); assert m.hold()==11 and m.nodes[m.title]['text']=='List 0'
m.pick(4); m.advance(0); assert m.opened[-1]==('localmusic/playlistsmore_page',2); passed()
for row in (0,1):  # its songs, by cd_num 10's query
    m=PlaylistCoverMachine(); m.word(syms['p_deque_playlist'],m.deque(m.lists[::-1]))
    assert m.run(row) is None and m.query[:2]==('getMusicByPlayList',10) and len(m.names())==5; passed()
# ... each runs once the menu's dialog is destroyed (its close may still be animating, the dialog on top, and the
# Playlists page's own click acts only on the top page), and from the pass after: the covers never close inside the
# dialog's destroy.
def destroyed(m,w):  # w gone from the stack, then its destroy handlers, in order
    if w in m.stack: m.stack.remove(w); m.top=m.stack[-1]
    for t,f,ctx in list(m.nodes[w].get('handlers',())):
        if t==O['EVT_DESTROY']: m.call(address=f,args=(ctx,m.event,0,0),gap=0,clear=False)
for row,edit,theme in ((5,0,None),(6,1,'1'),(7,2,'1')):
    if theme: CONFIG.update(THEME=theme)
    try: m=ClosingCoverMachine()
    finally: CONFIG.pop('THEME',None)
    if theme: classic_light_boot(m)
    m.closing=[]; m.press(100); assert m.hold()==11 and m.release()==0; dlg=m.top
    m.pick(row); m.advance(0,clear=False); m.advance(0,clear=False)
    assert m.closing==[dlg] and m.top==dlg and not m.edits,(m.closing,m.edits)
    destroyed(m,dlg); assert not m.edits; m.advance(0,clear=False)
    assert m.edits==[edit] and [o[0] for o in m.opened]==['dialog/sortselect_dialog'],(m.edits,m.opened); passed()
m=PlaylistCoverMachine(); m.word(syms['p_deque_playlist'],m.deque(m.lists[1:]))  # List 0 deleted under the covers
m.press(100); assert m.hold()!=11 and not any(p[0]=='dialog/sortselect_dialog' for p in m.opened); passed()
# Back out without opening a playlist. A rename or move keeps its cover, a deletion starts at the first.
m=PlaylistCoverMachine()
m.word(m.slide+O['SLIDE_INDEX'],1)
f,ctx=m.handler(m.slide,O['EVT_VALUE_CHANGED']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
m.word(m.lists[1]+O['REC_TITLE'],m.string('Renamed'))
for order,at,title in (([0,2,1],2,'Renamed'),([0,2],0,'List 0')):
    m.close(); m.stack.remove(m.page); m.top=m.under
    lists=m.deque([m.lists[i] for i in order])
    m.word(syms['p_deque_playlist'],lists)
    assert m.call(address=payload_syms['coverflow_playlists'],args=(lists,0,0,0),gap=0)==1
    m.page=m.top; m.slide=m.find('slide_menu')
    assert m.get(m.slide+O['SLIDE_INDEX'])==at and m.nodes[m.find('hscroll_label')]['text']==title
passed()
# More's Rename or Delete over the covers: as the covers come back to the front the playlists are read again
# (getAllPlayList, the page under them keeping its list), a deleted one's cover gone, the centre on its playlist; nothing
# changed, the covers stay; none left, the covers close for the list.
cover_cd=lambda m: m.get(m.call(address=payload_syms['coverflow_playlist'],args=(m.page,0,0,0),gap=0)+O['REC_DISC'])
m=PlaylistCoverMachine(); m.word(m.slide+O['SLIDE_INDEX'],1); m.advance(0)
assert pl_front(m)==m.slide and len(m.nodes[m.slide]['children'])==3; passed()
m.heads=m.lists[1:]; s=pl_front(m)  # List 0 deleted
assert len(m.nodes[s]['children'])==2 and m.get(s+O['SLIDE_INDEX'])==0 and cover_cd(m)==11,(m.get(s+O['SLIDE_INDEX'])); passed()
m.heads=[]; closes=sum(c[0]=='window_manager_close_window_force' for c in m.calls); pl_front(m)
assert sum(c[0]=='window_manager_close_window_force' for c in m.calls)==closes+1; passed()
# A Rename under the covers: the covers show the new name and so does the hold's title, from the cover's own record, the
# live list (p_deque_playlist) keeping the old name until the page is on top; More… still goes by its index there.
m=PlaylistCoverMachine(); m.word(m.slide+O['SLIDE_INDEX'],1); m.advance(0)
new_one=m.song('Renamed',4); m.word(new_one+O['REC_TITLE'],m.string('Renamed')); m.word(new_one+O['REC_DISC'],11)
m.heads=[m.lists[0],new_one,m.lists[2]]; pl_front(m); assert cover_cd(m)==11
m.press(100); assert m.hold()==11 and m.release()==0 and m.nodes[m.title]['text']=='Renamed',m.nodes[m.title]['text']
m.pick(4); m.advance(0); assert m.opened[-1]==('localmusic/playlistsmore_page',1); passed()
# New Playlist and Select Playlists… (playlists.c playlists_edit): the covers close (coverflow_playlists_close) and New
# runs as the page's own: Classic's row's target, Minimal's toolbar button, stock's dialog either way. Select Playlists…
# (Classic's alone) is stock's select mode, Import in it. With no covers up, nothing.
for classic in (True,False):
    m=pl_edit(0,classic); assert m.shut==1 and m.top==m.page and m.dialogs==['dialog/addplaylist_dialog'] and m.navbar()==0
    assert m.bar()==m.before or classic,(m.bar(),m.before); passed()  # Minimal's toolbar keeps its own words
m=pl_edit(1); assert m.shut==1 and m.top==m.page and m.navbar()==1 and not m.dialogs
assert m.rows()==['Select All']+LISTS+['Import Playlists','Done'] and m.bar()=='Select Playlists'; passed()
m=pl_edit(2); assert m.shut==1 and m.top==m.page and m.navbar()==0 and m.confirms and any(c[0]=='importPlayList' for c in m.calls); passed()  # Import, not select mode's
m=pl_edit(0,classic=False,theme='2'); assert m.shut==1 and m.top==m.page and m.dialogs==['dialog/addplaylist_dialog'] and m.navbar()==0 and m.bar()==m.before; passed()
for edit in (0,1):
    m=pl_edit(edit,covers=False); assert m.shut==1 and m.top==m.page and not m.dialogs and m.navbar()==0; passed()

# USB Storage's page, every theme: the card's LUN read open, then empty, is the computer's eject: OK to Disconnect, once.
# Empty before it was ever open, or no file (no gadget), is no eject; Audio and DAC have no poll.
USB_LUN='/sys/kernel/config/usb_gadget/storage_demo/functions/mass_storage.msg/lun.0/file'
for theme_ in '102':
    m,win,_,_,info,*_=usb_page(0,theme_=theme_,machine=UsbMachine)
    said=lambda: {n.get('text') for n in m.nodes.values() if isinstance(n,dict) and n.get('visible',1)} & {'Connected','OK to Disconnect'}
    for data in (None,b'',b'/dev/mmcblk0p1\n'):
        if data is not None: m.files[USB_LUN]=data
        m.advance(500); assert 'OK to Disconnect' not in said() and m.timers,(theme_,data)
    m.files.pop(USB_LUN); m.advance(500); assert 'OK to Disconnect' not in said() and m.timers,theme_  # torn down after a path: no eject
    m.files[USB_LUN]=b''; m.advance(500); assert 'OK to Disconnect' in said() and not m.timers and [c[1] for c in m.calls if c[0]=='widget_invalidate_force']==[win],theme_
    if theme_=='1': assert said()=={'OK to Disconnect'} and m.nodes[named(m,win,'msg_line')]['text']==''
    else: assert m.nodes[info]['visible']==0
    m,*_=usb_page(1,theme_=theme_,machine=UsbMachine); assert not m.timers
passed()
m=AlbumRateMachine(); m.open(); m.word(m.slide+O['SLIDE_INDEX'],1); a1=m.aid(m.albums[1])
assert m.menu()==[*COVER_ALBUM,'Add to Playlist','Go to Artist','Random Album','Sort: Album'] and m.top==m.page; passed()
# The rating panel under Classic: no opaque fill of its own; the gloss, one fill per row of its 110; "3 Hearts".
rk=classic_light_new(AlbumRateMachine); rk.mock('strstr@GLIBC_2.0'); rk.open(); rk.word(rk.slide+O['SLIDE_INDEX'],1); assert rk.run(4) is None and rk.panel()
rp=rk.panel(); assert rk.nodes[rp]['style:normal:bg_color']==0 and 'style:normal:round_radius' not in rk.nodes[rp] and wbox(rk,rp)[2:]==(320,126)  # the panel's 304 x 110, its ring and soft shadow
assert wbox(rk,rp)[2:]==art_size('classic_light_rate_shadow')  # the image the C's numbers hold
rc=rk.nodes[rp]['children'][0]; assert wbox(rk,rc)==(8,14,304,28) and wbox(rk,rk.nodes[rp]['children'][1])==(20,51,56,56) and wbox(rk,rk.nodes[rp]['children'][5])==(244,51,56,56)
assert rk.nodes[rc]['style:normal:font_name']=='classic-light' and rk.nodes[rc]['style:normal:font_size']==22 and wbox(rk,rc)[3]>=22
hw,hh=art_size('classic_light_heart_on_l'); assert (hw,hh)==(32,30) and (20+(56-hw)//2-8,51+(56-hh)//2-6)==(24,58)  # centred in its box: on the panel where it's approved
assert rk.nodes[rk.nodes[rp]['children'][0]]['style:normal:text_color']&0xffffffff==color_t(0xffffff)  # the ink, black, the light half's style hook flips
rk.bands=[]; rk.image_draws=[]; rk.calls=[]; rk.call(address=HOOKS['widget_on_paint_background'][0],args=(rp,rk.canvas,0,0),gap=0)
ring,rest=round_box(rk.bands,7,5,306,112,13); flat,rest=round_box(rest,8,6,304,110,12); assert not rest and set(flat)=={color_t(0xffffff)}  # one colour, the gloss's top
assert set(ring)=={color_t(CL_BAR_LINE['1'])} and all(0<=b[0] and b[0]+b[2]<=320 for b in rk.bands)  # the ring, inside the widget's rect
assert rk.image_draws[-1][1][:2]==(0,0) and 'classic_light_rate_shadow' in [rk.text(c[2]) for c in rk.calls if c[0]=='widget_load_image']; passed()
assert rk.caption()=='Unrated'; rk.call(O['KEY_NEXT']); assert rk.caption()=='1 Heart'; rk.call(O['KEY_NEXT']); rk.call(O['KEY_NEXT']); assert rk.caption()=='3 Hearts' and rk.hearts()==['classic_light_heart_on_l']*3+['classic_light_heart_off_l']*2; passed()
rd=built_with(AlbumRateMachine,dict(THEME='1',LIGHT='0'))
rd.mock('strstr@GLIBC_2.0'); rd.open(); rd.word(rd.slide+O['SLIDE_INDEX'],1); assert rd.run(4) is None; rd.call(O['KEY_NEXT']); assert rd.hearts()==['classic_light_heart_on_d']+['classic_light_heart_off_d']*4; passed()  # the dark half's ink
# Classic's rating picker: a window over it would take its Return and its taps, so Enlarged Album Art's countdown waits while it's up. A tap outside it, on
# a clear widget over the page, leaves it as Return does; closed, that widget takes no touch and the countdown runs. Minimal has neither.
rk=classic_light_new(AlbumRateMachine); rk.mock('strstr@GLIBC_2.0'); rk.open(); rk.word(rk.slide+O['SLIDE_INDEX'],1); assert rk.run(4) is None and rk.panel()
kids=rk.nodes[rk.page]['children']; out=next(w for w in kids if rk.nodes[w].get('name')=='rate_out')
assert kids.index(out)<kids.index(rk.panel()) and wbox(rk,out)==(0,0,rk.get(rk.page+O['W_W']),rk.get(rk.page+O['W_H'])) and rk.nodes[out]['clickable']=='true' and rk.nodes[out].get('visible',1)
assert rate_poll(rk)==O['BC_IDLE_FULL']
f,ctx=rk.handler(out,O['EVT_CLICK']); assert rk.call(address=f,args=(ctx,rk.event,0,0),gap=0)==11 and rk.panel()  # no press came down on it: no tap (#303)
d,dctx=rk.handler(out,O['EVT_POINTER_DOWN']); rk.call(address=d,args=(dctx,rk.event,0,0),gap=0); assert rk.call(address=f,args=(ctx,rk.event,0,0),gap=0)==11
assert rk.panel() is None and not rk.nodes[out]['visible'] and rk.kept()==[] and rate_poll(rk)==5
assert rk.run(4) is None and rk.panel() and rk.nodes[out]['visible'] and rk.call(O['KEY_RETURN'])==11 and rk.panel() is None and not rk.nodes[out]['visible']; passed()
rm=AlbumRateMachine(); rm.open(); rm.word(rm.slide+O['SLIDE_INDEX'],1); assert rm.run(4) is None and rm.panel()
assert not [w for w in rm.nodes[rm.page]['children'] if rm.nodes[w].get('name')=='rate_out'] and rate_poll(rm)==5; passed()
# A hold menu's rows act on the page under it under Classic: every row, both halves, Cover Flow's cover and Library's Albums.
for light in '01':
    fm=classic_half(AlbumRateMachine,light); fm.open(); fm.word(fm.slide+O['SLIDE_INDEX'],1); a1=fm.aid(fm.albums[1])
    assert hold_pick(fm,4) is None and fm.top==fm.page and fm.panel() and fm.nodes[fm.page]['name']=='coverflow_page'
    for k in [O['KEY_NEXT']]*3: assert fm.call(k)==11
    assert fm.call(O['KEY_CENTER'])==11 and fm.panel() is None and fm.kept()==[(a1&~7)|3] and not song_side_effects(fm)  # the existing path: the album's table, no song touched
    assert hold_pick(fm,3) is None and fm.kept()==[(a1&~7)|5]  # Add to Favourites
    fm=classic_half(AlbumRateMachine,light); fm.open(); fm.word(fm.slide+O['SLIDE_INDEX'],1)
    assert hold_pick(fm,0) is None and fm.top==fm.page and fm.query[:1]==('getMusicByAlbum',); passed()  # Play Next finds the cover's album
    fm=classic_half(AlbumRateMachine,light,page='album_page',cls=O['CLASS_ALBUMS'],pos=2); fm.page=fm.top
    assert hold_pick(fm,4) is None and fm.top==fm.page and fm.panel(); passed()
# Folder's selected row: stock's foreground rebuilds the table's rows, so the list draws its chevron by the row's record, a folder's and not a song's; its own image draws none.
fc=classic_light_new(QueueMachine,page='folder_page'); fc.word(fc.surface+O['W_PARENT'],fc.top); fc.word(fc.top+O['W_PARENT'],fc.wm); fc.call(); fc.paint(fc.surface); assert fc.bands and not fc.icons  # a song's
for r in range(4): fc.word(fc.row(r)+O['REC_TYPE'],4)
fc.paint(fc.surface); assert [i[0] for i in fc.icons]==[317+25] and 'classic_light_chevron' in loaded(fc)
img=fc.node('image','img_into',image='list_into'); row=fc.nodes[fc.surface]['children'][0]; btn=fc.nodes[row]['children'][0]; fc.nodes[btn]['children'].append(img); fc.word(img+O['W_PARENT'],btn); fc.word(img+O['W_W'],50); fc.word(img+O['W_H'],32); fc.paint(img); assert not fc.icons; passed()
# A Play/Pause hold with no menu: stock has none, so its release plays or pauses (Minimal keeps that); Classic's hold does nothing, release included, unless the screen's off.
assert bare_hold(classic_light_new(QueueMachine,page='sysset_page'))==(11,0) and bare_hold(QueueMachine(page='sysset_page'))==(0,1); passed()
assert bare_hold(classic_light_new(QueueMachine,page='folder_page'),0)==(11,0) and bare_hold(QueueMachine(page='folder_page'),0)==(0,1); passed()  # a row no menu holds, as a playlist file in Folder
hm=classic_light_new(QueueMachine,page='sysset_page'); hm.byte(syms['g_backlight_status'],0); hm.t=7001; hm.press(hm.t); assert hm.hold()==0; passed()
# Add, then Remove from Favourites: 5 hearts, then none; the other covers stay unrated.
assert m.run(3) is None and m.kept()==[(a1&~7)|5] and [c[2] for c in fav_calls(m,'batch_add_file')]==[0xf00a] and not fav_calls(m,'deleteMusicFromFav')
assert m.menu()[3:5]==['Remove from Favourites','Rate Album  ♥♥♥♥♥']
assert m.run(3) is None and m.kept()==[] and fav_calls(m,'deleteMusicFromFav') and not fav_calls(m,'batch_add_file')
m.word(m.slide+O['SLIDE_INDEX'],0); assert m.menu()[3:5]==['Add to Favourites','Rate Album']
m.word(m.slide+O['SLIDE_INDEX'],1); passed()
# The picker over the covers, on the album's hearts; the wheel moves the rating, never the covers.
assert m.run(4) is None and m.caption()=='Unrated' and m.hearts()==['play_unfav']*5
for _ in range(3): assert m.call()==11
assert m.caption()=='3 of 5' and m.hearts()==['play_fav']*3+['play_unfav']*2 and m.get(m.slide+O['SLIDE_INDEX'])==1 and not m.slides
# Hold Play/Pause meanwhile opens nothing, and its release does not toggle playback.
m.press(9000); assert m.hold()==11 and m.top==m.page and m.release()==0 and m.panel(); passed()
# Return leaves it as it was (taken before the page's own Return), and Coverflow stays; Centre saves, without opening
# the cover.
assert m.call(O['KEY_RETURN'])==11 and m.panel() is None and m.homes==0 and m.top==m.page and m.kept()==[]
assert m.rate(3) is None and m.kept()==[(a1&~7)|3] and not song_side_effects(m)
m.advance(500); assert not m.plays and m.find('scroll_view')==0 and m.nodes[m.get(m.slide+O['W_PARENT'])]['visible']; passed()
# Every rating, each shown on the menu's row; 0 unrated, 5 the favourite.
for want in range(6):
    m.rate(want); assert m.kept()==([(a1&~7)|want] if want else [])
    rows=m.menu(); assert rows[4]==('Rate Album  '+'♥'*want+'♡'*(5-want) if want else 'Rate Album')
    assert rows[3]==('Remove from Favourites' if want==5 else 'Add to Favourites')
passed()
# Five is its favourite by the picker too: its songs in on reaching it, again on saving it again, out on leaving it.
m.rate(0); m.rate(4); assert not fav_calls(m,'batch_add_file') and not fav_calls(m,'deleteMusicFromFav')
for want,added,removed in ((5,1,0),(5,1,0),(3,0,1),(2,0,0)):
    m.rate(want); assert (len(fav_calls(m,'batch_add_file')),bool(fav_calls(m,'deleteMusicFromFav')))==(added,bool(removed)),want
m.rate(0); passed()
# A tap on a heart saves that many.
assert m.run(4) is None; heart=m.nodes[m.panel()]['children'][2]; f,ctx=m.handler(heart,O['EVT_CLICK'])
d,dctx=m.handler(heart,O['EVT_POINTER_DOWN']); m.call(address=d,args=(dctx,m.event,0,0),gap=0)  # its press, then its click
m.call(address=f,args=(ctx,m.event,0,0),gap=0); assert m.panel() is None and m.kept()==[(a1&~7)|2]; passed()
# Kept across boots, apart from the songs' table.
m2=AlbumRateMachine(files={ALBUM_RATES:m.files[ALBUM_RATES]}); m2.open(); m2.word(m2.slide+O['SLIDE_INDEX'],1)
assert m2.menu()[4]=='Rate Album  ♥♥♡♡♡' and '/mnt/data/ringnav-ratings' not in m2.files; passed()
# Another cover centred, or the page gone, before Centre: nothing is saved.
assert m.run(4) is None; m.call(); m.word(m.slide+O['SLIDE_INDEX'],0)
assert m.call(O['KEY_CENTER'])==11 and m.toasts[-1][3]=='Album changed' and m.kept()==[(a1&~7)|2]
m.word(m.slide+O['SLIDE_INDEX'],1); assert m.run(4) is None and m.panel()
for t,f,ctx in m.nodes[m.page]['handlers']:
    if t==O['EVT_DESTROY']: m.call(address=f,args=(ctx,m.event,0,0),gap=0)
m.stack.remove(m.page); m.top=m.stack[-1]; m.open(); assert m.panel() is None and m.call()==11 and m.slides; passed()
# A full table and a failed write report it, the rating as it was.
full=b''.join(struct.pack('<I',(i+1)<<3|1) for i in range(O['RATE_SLOTS']))
m=AlbumRateMachine(files={ALBUM_RATES:full}); m.open(); m.word(m.slide+O['SLIDE_INDEX'],1)
assert m.run(3)=='Ratings are full' and m.files[ALBUM_RATES]==full and m.rate(4)=='Ratings are full'; passed()
m=AlbumRateMachine(); m.open(); m.word(m.slide+O['SLIDE_INDEX'],1); m.fail_write=True
assert m.run(3)=='Rating not saved' and m.menu()[3:5]==['Add to Favourites','Rate Album'] and ALBUM_RATES not in m.files; passed()
# A malformed slot (6 or 7 hearts) reads unrated; a truncated file reads empty.
for data in (struct.pack('<I',(a1&~7)|7).ljust(4*O['RATE_SLOTS'],b'\0'),b'\x05\0'):
    m=AlbumRateMachine(files={ALBUM_RATES:data}); m.open(); m.word(m.slide+O['SLIDE_INDEX'],1)
    assert m.menu()[3:5]==['Add to Favourites','Rate Album']; passed()
# An album is album_cmp's: its name and album artist, else its folder (disc folders as one), ASCII case aside but
# the folder's; the song artist never counts, so a compilation is one album. The Unknown card is one album.
def rec(album='Album',aa=None,path='/m/A/1.mp3',artist='Artist',rid=1):
    r=m.song('x'); m.word(r+O['REC_ID'],rid&0xffffffff); m.word(r+O['REC_PATH'],m.string(path)); m.word(r+O['REC_ARTIST'],m.string(artist))
    m.word(r+O['REC_ALBUM'],m.string(album) if album is not None else 0); m.word(r+O['REC_ALBUM_ARTIST'],m.string(aa) if aa else 0)
    return r
same=[(rec(aa='Band'),rec(album='ALBUM',aa='band',path='/x/2.mp3',artist='Other')),
      (rec(path='/m/A/CD1/1.mp3'),rec(path='/m/A/Disc 2/1.mp3')),
      (rec(path='/m/A/1.mp3',artist='One'),rec(path='/m/A/2.mp3',artist='Two')),
      (rec(album='',path='/m/A/1.mp3'),rec(album=None,path='/m/A/2.mp3')),
      (rec(rid=-1,album='Unknown Album'),rec(rid=-1,album=None,path='/z/9.mp3'))]
apart=[(rec(aa='Band'),rec(aa='Other')),(rec(path='/m/A/1.mp3'),rec(path='/m/B/1.mp3')),(rec(path='/m/A/1.mp3'),rec(path='/m/a/1.mp3')),
       (rec(),rec(album='Other')),(rec(aa='Band'),rec()),(rec(rid=-1),rec())]
assert all(m.aid(x)==m.aid(y)!=0 for x,y in same) and all(m.aid(x)!=m.aid(y) for x,y in apart); passed()
# Classic: a sub-folder pushes stock's table in, and Back the folder above from the left. A click that
# queues a file and the Back that leaves the page don't move it, nor does a push still running throw it off.
for t,want in (('0',[]),('1',[(375,0),(-375,0)])):
    m,w=folder_push(t); folder_step(m,w,0); assert m.x_pushes()==[]  # a file: queued, the layer as it was
    folder_step(m,w,1); assert m.x_pushes()==want[:1],(t,m.x_pushes()); folder_step(m,w,-1,True); assert m.x_pushes()==want,(t,m.x_pushes())
    assert t=='1' or not any(c[0]=='widget_lookup' for c in m.calls); passed()
m,w=folder_push('1'); m.byte(syms['g_folder_layer'],1); folder_step(m,w,-1,True); assert m.x_pushes()==[]; passed()
m,w=folder_push('1'); folder_step(m,w,1); m.advance(50); assert signed(m.get(m.table+O['W_X']))>0
folder_step(m,w,1); assert m.x_pushes()==[(375,0)]*2; m.advance(200); assert m.get(m.table+O['W_X'])==0; passed()
# Classic: an artist's text albums push their tracks in, and Return pushes the albums back. The
# covers and Go to Album, which have no list under the tracks, don't.
m=at_theme('1',CoverflowMachine); m.config['ARTISTCF']='2'; m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start'); dq=m.deque(m.albums[:2]); m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
assert m.call(address=payload_syms['coverflow_artist'],args=(dq,0,0,0),gap=0)==1; m.page=m.top; view=m.find('scroll_view'); assert m.x_pushes()==[]
f,ctx=m.handler(m.nodes[view]['children'][0],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.advance(0); assert m.x_pushes()==[(375,0)]
assert m.key()==11 and m.x_pushes()==[(375,0),(-375,0)]; passed()
m=at_theme('1',CoverflowMachine); m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start'); m.open(); m.tracks(0); assert m.key()==11 and m.x_pushes()==[]; passed()
m=at_theme('1',CoverflowMachine); m.config['ARTISTCF']='2'; m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start'); dq=m.deque(m.albums[:2]); m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
assert m.call(address=payload_syms['coverflow_artist'],args=(dq,0,0,0),gap=0)==1; m.calls=[]
assert m.call(address=payload_syms['coverflow_goto_album'],args=(m.albums[0],0,0,0),gap=0)==1 and m.x_pushes()==[]; passed()
# An artist's albums in Coverflow (coverflow_artist) have the same rows and picker; Return leaves the picker first.
m=AlbumRateMachine(); dq=m.deque(m.albums[:2]); m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
assert m.call(address=payload_syms['coverflow_artist'],args=(dq,0,0,0),gap=0)==1; m.page=m.top; m.slide=m.find('slide_menu')
assert m.menu()==[*COVER_ALBUM,'Add to Playlist','Go to Artist','Random Album'] and m.rate(5) is None and m.kept()==[(m.aid(m.albums[0])&~7)|5]
assert m.run(4) is None and m.call(O['KEY_RETURN'])==11 and m.panel() is None and m.top==m.page; passed()
# An artist's covers stop at both ends (All Albums the last): a step past kicks the end and springs it back, never wrapping.
w=m.slide; index=lambda: m.get(w+O['SLIDE_INDEX'])
assert m.call(O['KEY_PREV'],gap=500)==11; _,kick,goal,_=slide(m,w); assert kick>0 and goal==0
m.advance(300); assert index()==0 and not m.slides
for i in (1,2): m.call(O['KEY_NEXT'],gap=500); m.advance(300); assert index()==i
m.call(O['KEY_NEXT'],gap=500); assert slide(m,w)[1:3]==(-kick,0)
m.advance(300); assert index()==2 and not m.slides and m.get(w+O['SLIDE_OFFSET'])==0; passed()
# The covers' Return closes the unseen artist page under them first, so the Artists list is next.
artist=m.stack[0]; m.stack.insert(0,m.node('window','localclass_page')); m.nodes[m.wm]={'children':m.stack}; m.mock('navigator_back','window_manager_close_window_force')
f,ctx=m.handler(m.page,O['EVT_KEY_UP'])
assert m.call(O['KEY_RETURN'],address=f,args=(ctx,m.event,0,0),gap=0)==11
calls=[c for c in m.calls if c[0] in ('window_manager_close_window_force','navigator_back')]
assert [c[0] for c in calls]==['window_manager_close_window_force','navigator_back'] and calls[0][1:3]==(m.wm,artist); passed()
# Go to Album from a song played in Coverflow: one coverflow_page, on the album's tracks with no covers under them
# (the open one closes); Return goes back to where you were. An album with no tracks opens nothing.
m=CoverflowMachine(); old=m.open(); m.tracks(); m.mock('navigator_back','window_manager_close_window_force',prefix='c:')
assert m.call(address=payload_syms['coverflow_goto_album'],args=(m.albums[1],0,0,0),gap=0)==1
m.page=m.top; assert m.page!=old and [c[2] for c in m.calls if c[0]=='window_manager_close_window_force']==[old]
assert not m.find('slide_menu') and m.texts()[:3]==['Album 1','T1','T2']  # no lengths: one line a song, no artist
assert m.call(address=payload_syms['coverflow_shows_album'],args=(m.albums[1],0,0,0),gap=0)==1
assert m.call(address=payload_syms['coverflow_shows_album'],args=(m.albums[0],0,0,0),gap=0)==0
f,ctx=m.handler(m.page,O['EVT_KEY_UP']); assert m.call(O['KEY_RETURN'],address=f,args=(ctx,m.event,0,0),gap=0)==11
assert [c[0] for c in m.calls].count('navigator_back')==1 and not m.find('slide_menu'); passed()
# The covers' caption is the album artist with Artists: Album Artist, when tagged (a compilation's "Various Artists" or
# its compiler), else the artist.
for kind,aa,want in ((1,'Various Artists','Various Artists'),(2,'Various Artists','Bobby Womack'),(1,'','Bobby Womack')):
    m=CoverflowMachine(); m.word(syms['artist_type'],kind)
    m.word(m.albums[0]+O['REC_ARTIST'],m.string('Bobby Womack')); m.word(m.albums[0]+O['REC_ALBUM_ARTIST'],m.string(aa))
    m.open(); assert m.texts()[:2]==['Album 0',want],m.texts(); passed()
m=CoverflowMachine(); m.found=[]; top=m.top
assert m.call(address=payload_syms['coverflow_goto_album'],args=(m.albums[0],0,0,0),gap=0)==0 and m.top==top; passed()
# Its hold menu row: Coverflow open, or Artist albums: Coverflow, goes there; else, or with no tracks, playerjumpinfo_page.
for cf_open,view,found,want in ((True,'0',True,'coverflow_page'),(False,'1',True,'coverflow_page'),(False,'0',True,'playerjumpinfo_page'),
                                (True,'1',False,'playerjumpinfo_page')):
    m=CoverflowMachine(cls=0xf001); m.config['ARTISTCF']=view
    if cf_open: m.open_pages.add('coverflow_page')
    if not found: m.found=[]
    page=m.top; assert m.run(4,steps=2) is None and m.top!=page
    assert m.nodes[m.top].get('name')==want or m.opened[-1][0]==want; passed()
# An artist's All Albums card, after the covers, plays every album from the first song as a library queue: the
# covers' order, each album's songs in album order. A Play/Pause hold on it opens nothing; one album has no card, nor
# have two with Show Action Covers off.
for albums,want,config in (([1,0],['c','d','a','b'],{}),([0],None,{}),([1,0],None,{'CFCARDS':'0'})):
    m=AllAlbums(); m.config.update(config); m.by_album={'Album 0':[track(m,'b','/p/b',1,2),track(m,'a','/p/a',1,1)],
                               'Album 1':[track(m,'d','/p/d',2,1),track(m,'c','/p/c',1,1)]}
    m.top=m.node('window','artistinfo_page'); m.stack=[m.top]
    assert m.call(address=payload_syms['coverflow_artist'],args=(m.deque([m.albums[i] for i in albums]),0,0,0),gap=0)==1
    m.page=m.top; m.slide=m.find('slide_menu'); cards=m.nodes[m.slide]['children']
    assert len(cards)==len(albums)+(want is not None)
    if want:
        m.word(m.slide+O['SLIDE_INDEX'],2); m.press(100); assert m.hold()==0 and m.top==m.page
        f,ctx=m.handler(cards[2],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.advance(0)
        assert m.plays[-1][2:]==(0,0xf001,2) and m.play_names==want,(m.plays,m.play_names)
    passed()
# Library Albums rows rate as covers do, their album split as Coverflow's.
m=AlbumRateMachine(page='album_page',cls=O['CLASS_ALBUMS']); m.page=m.top; a0=m.aid(m.row(0))
assert m.menu()==[*COVER_ALBUM,'Add to Playlist','Go to Artist','Sort: Album']
assert m.rate(4) is None and m.kept()==[(a0&~7)|4] and not song_side_effects(m)
assert m.run(3) is None and m.kept()==[(a0&~7)|5]; passed()
# A browse change under the picker saves nothing.
assert m.run(4) is None; m.u.mem_write(syms['g_folder_path'],b'/elsewhere\0')
assert m.call(O['KEY_CENTER'])==11 and m.toasts[-1][3]=='Album changed' and m.kept()==[(a0&~7)|5]; passed()
# An artist's albums tab (Grid): each row's album found among the split albums when the tab loads.
m=ArtistMachine(page='artistinfo_page',cls=0xff01,rows=2); m.word(syms['g_local_classinfo_save'],0xff01)
m.split=[m.song('Baroness')]; m.word(m.split[0]+O['REC_ALBUM_ARTIST'],m.string('Baroness'))
m.call(address=HOOKS['load_localartist_list'][0],args=(1,0,0,0),gap=0)
assert menu(m)==('Album',[*COVER_ALBUM,'Add to Playlist']); passed()
# Split Artists: a row whose tag names the page's artist among others carries the artist alone, as its album opens by it.
for on,want in (('0','Baroness; Kylesa'),('1','Baroness')):
    m=ArtistMachine(page='artistinfo_page',cls=0xff01,rows=2); m.config.update(SPLITARTISTS=on); info=syms['g_local_classinfo_save']
    m.word(info,0xff01); m.u.mem_write(info+0x10d,b'Baroness\0'); m.word(m.row(0)+O['REC_ARTIST'],m.string('Baroness; Kylesa'))
    m.call(address=HOOKS['load_localartist_list'][0],args=(1,0,0,0),gap=0)
    rows=m.items(m.get(syms['p_deque_showlist'])); assert want in [m.text(m.get(r+O['REC_ARTIST'])) for r in rows if m.get(r+O['REC_ARTIST'])],on
passed()
# Library > Era: a row per decade with dated music, oldest first, its albums counted (an album's year its tracks'
# latest); undated albums, audiobooks, podcasts and M4B left out. A decade's page: Play All, Shuffle, then its
# albums by year, each "Artist • year".
m=EraMachine(ERA_SONGS); assert m.open_era()==['Era','80s','1 album','90s','2 albums','2000s','1 album']
assert m.nodes[m.top]['name']=='era_page' and m.closed_db==1; passed()
into=lambda: [m.nodes[m.nodes[r]['children'][-1]].get('image')=='list_into' for r in m.nodes[m.find('scroll_view')]['children']]
assert into()==[True]*3  # a decade opens its albums
assert m.decade(1)==['90s','Play All','2 albums','Shuffle','Every song, shuffled','Alpha','A1 \u2022 1990','Beta','Beta Band \u2022 1999']
assert m.nodes[m.top]['name']=='era_albums_page' and into()==[False,False,True,True]; passed()  # an album opens Coverflow
# Era's direct SQLite queries respect markers before counting/grouping and nested exceptions.
for restore in (False,True):
    m=EraMachine(ERA_SONGS+[('Hidden','Artist','Artist','/mnt/mmc/Hidden/a.flac',1970),
                        ('Restored','Artist','Artist','/mnt/mmc/Hidden/Keep/a.flac',1985)])
    m.scope_tree={'/mnt/mmc':[('Hidden',4)],'/mnt/mmc/Hidden':[('Keep',4)],'/mnt/mmc/Hidden/Keep':[]}
    m.scope_markers={'/mnt/mmc/Hidden/database.ignore'}
    if restore: m.scope_markers.add('/mnt/mmc/Hidden/Keep/database.unignore')
    m.scope_scan()
    assert m.open_era()==['Era','80s','2 albums' if restore else '1 album','90s','2 albums','2000s','1 album']
    shown=m.decade(0)
    assert ('Restored' in shown)==restore and 'Hidden' not in shown
    passed()
# The full library is counted past stock's old 20,000-song limit, with a bounded SQLite cache.
m=EraMachine((f'Large {i//10}','Artist','Artist',f'/mnt/mmc/music/large/{i}.flac',2020) for i in range(65000))
assert m.open_era()==['Era','2020s','6500 albums']
assert m.db.execute('PRAGMA cache_size').fetchone()==(64,)
assert m.db.execute('PRAGMA temp_store').fetchone()==(1,); passed()
for failure in ('open','PRAGMA','select'):
    m=EraMachine(ERA_SONGS); m.fail=failure; top=m.top; m.open_era()
    assert m.top==top and m.toasts[-1][3]=='Era unavailable' and m.closed_db==1; passed()
# The ratings' copy on the card (ratings.c rc_*): the tables' hashes named again from the library, a page a poll.
RC_FILE='/mnt/mmc/.q2/data/ratings.tsv'; RC_HEAD='#song\thearts\tpath\tcue_start\n#album\thearts\tname\talbum_artist\tfolder\n#artist\thearts\tname\n'
RC_END='#end 00000000\n'  # the last line once every rating is named (a song no longer in the library keeps it off); no copy read here
class RatingsCopyMachine(FileMocks,EraMachine):
    FILE_FNS=FileMocks.FILE_FNS+('fseek@GLIBC_2.0',)  # a page of another Q2's copy (rc_lines)
    def __init__(self,songs,favs=()):
        super().__init__(); self.budget=2_000_000; self.mock('mkdir@GLIBC_2.0'); self.file_mocks('rc:',{'/proc/mounts':b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n'}); self.writes=0
        self.db.execute('drop table songtable')
        for t in ('songtable','myfav'): self.db.execute(f'create table {t}(id integer primary key,fileurl,time,album,albumsonger,songer)')
        self.db.executemany('insert into songtable(fileurl,time,album,albumsonger) values(?,?,?,?)',songs)
        self.db.executemany('insert into myfav(fileurl,time,album,albumsonger) values(?,?,?,?)',favs)
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        if not name.startswith('rc:'): return super().hook(u,address,size,unused)
        name=name[3:].split('@')[0]; a,b,c,d=[u.reg_read(r) for r in REGS]; self.writes+=name=='rename' and self.text(b)==RC_FILE
        self.returns(self.file_op(u,name,a,b,c,d),clobber=True)
    def rec(self,path,cue=0,album=None,artist=None):
        r=self.record((1,0,path,cue,0,'x')); self.word(r+O['REC_ALBUM'],self.string(album) if album is not None else 0)
        self.word(r+O['REC_ALBUM_ARTIST'],self.string(artist) if artist is not None else 0); return r
    def key(self,f,*a,**k): return self.call(address=payload_syms[f],args=(self.rec(*a,**k),0,0,0),gap=0)&0xffffffff
    def rate(self,songs=(),albums=()):  # (key, hearts) each, as the tables keep them
        for path,rows in (('/mnt/data/ringnav-ratings',songs),('/mnt/data/ringnav-album-ratings',albums)):
            self.files[path]=b''.join(struct.pack('<I',(k&~7)|h) for k,h in rows).ljust(4*O['RATE_SLOTS'],b'\0')
    def poll(self,ms=5000):  # that long on, then pages until the pass ends
        self.now+=ms; f=payload_syms['ratings_copy_poll']; self.call(address=f,args=(0,0,0,0),gap=0)
        while self.get(payload_syms['rc']): self.now+=1000; self.call(address=f,args=(0,0,0,0),gap=0)
    def copy_text(self): return self.files[RC_FILE].decode()
SONGS_RC=[('/mnt/mmc/m/a.flac',0,'Alpha','Band'),('/mnt/mmc/m/a2.flac',0,'Alpha','Band'),('/mnt/mmc/m/cue.flac',0,'Live','Band'),
          ('/mnt/mmc/m/cue.flac',30,'Live','Band'),('/mnt/mmc/CD1/1.flac',0,'Solo',None),('/mnt/mmc/CD2/1.flac',0,'Solo',None),
          ('/mnt/mmc/m/t\tab.flac',0,'Ta\tb','Ban\nd')]
FAV_RC=[('/mnt/mmc/m/fav.flac',0,'Other','Band')]
m=RatingsCopyMachine(SONGS_RC,FAV_RC)
aa=m.key('album_id','/mnt/mmc/m/a.flac',album='Alpha',artist='Band'); ab=m.key('album_id','/mnt/mmc/CD2/1.flac',album='Solo',artist='')
unknown=m.rec('/x'); m.word(unknown+O['REC_ID'],0xffffffff); au=m.call(address=payload_syms['album_id'],args=(unknown,0,0,0),gap=0)&0xffffffff
m.rate([(m.key('listen_key','/mnt/mmc/m/cue.flac',cue=30),3),(m.key('listen_key','/mnt/mmc/m/t\tab.flac'),1),
        (m.key('listen_key','/mnt/mmc/m/fav.flac'),2),(m.key('listen_key','/mnt/mmc/gone.flac'),4)],[(aa,5),(ab,2),(au,1)])
band=m.call(address=payload_syms['artist_id'],args=(m.string('band'),0,0,0),gap=0)&0xffffffff  # an artist, by its name
m.files['/mnt/data/ringnav-artist-ratings']=struct.pack('<I',(band&~7)|4).ljust(4*O['RATE_SLOTS'],b'\0')
# Five seconds after boot: My Fav's as 5 whatever is kept, the songs with a CUE start, an album once, the folder only where
# no album artist tells it apart, an artist once; a path with a tab and a song no longer in the library by their keys,
# so every rating is named and the copy ends with its mark.
m.poll(0); assert RC_FILE not in m.files; m.poll(4999); assert RC_FILE not in m.files
m.poll(1); text=m.copy_text()
ktab,kgone=m.key('listen_key','/mnt/mmc/m/t\tab.flac'),m.key('listen_key','/mnt/mmc/gone.flac')
assert text==RC_HEAD+'album\t1\tUnknown Album\t\t\nsong\t5\t/mnt/mmc/m/fav.flac\t\nalbum\t5\tAlpha\tBand\t\nartist\t4\tBand\nsong\t3\t/mnt/mmc/m/cue.flac\t30\n' \
    'album\t2\tSolo\t\t/mnt/mmc\n'+f'key\t1\t0\t{ktab&~7:08x}\nkey\t4\t0\t{kgone&~7:08x}\n#end 00000000\n',text
assert m.writes==1 and m.closed_db==1 and not m.get(payload_syms['rc']+4) and '/mnt/mmc/.q2/data/ratings.tsv.tmp' not in m.files; passed()
# Nothing due, nothing read; the same copy again isn't written; a change is, 5 s after the last of a run.
sql=len(m.sql); m.poll(); m.poll(); assert len(m.sql)==sql
due=payload_syms['ratings_copy_due']; m.call(address=due,args=(0,0,0,0),gap=0); m.poll(); assert len(m.sql)>sql and m.writes==1; passed()
m.db.execute('delete from myfav'); m.call(address=due,args=(0,0,0,0),gap=0); m.poll(4999); assert m.writes==1
m.call(address=due,args=(0,0,0,0),gap=0); m.poll(4999); assert m.writes==1; m.poll(1); assert m.writes==2 and 'fav.flac' not in m.copy_text(); passed()
# The card away (USB storage): it waits, then writes.
m.db.execute("insert into myfav(fileurl,time) values('/mnt/mmc/m/a.flac',0)"); mounts=m.files['/proc/mounts']; m.files['/proc/mounts']=b'none /mnt/data ubifs rw 0 0\n'
sql=len(m.sql); m.call(address=due,args=(0,0,0,0),gap=0); m.poll(); assert len(m.sql)==sql and m.writes==2
m.files['/proc/mounts']=mounts; m.poll(); assert m.writes==3 and 'song\t5\t/mnt/mmc/m/a.flac\t\n' in m.copy_text(); passed()
# USB storage taking the card during a pass: nothing written, and due again once it's back.
m.db.execute("insert into myfav(fileurl,time) values('/mnt/mmc/m/u.flac',0)"); m.call(address=due,args=(0,0,0,0),gap=0); m.now+=5000
f=payload_syms['ratings_copy_poll']; m.call(address=f,args=(0,0,0,0),gap=0); assert m.get(payload_syms['rc'])
m.files['/proc/mounts']=b'none /mnt/data ubifs rw 0 0\n'; writes=m.writes
while m.get(payload_syms['rc']): m.now+=1000; m.call(address=f,args=(0,0,0,0),gap=0)
assert m.writes==writes; m.files['/proc/mounts']=mounts; m.poll(); assert m.writes==writes+1 and 'u.flac' in m.copy_text()
m.db.execute("delete from myfav where fileurl like '%u.flac'"); m.call(address=due,args=(0,0,0,0),gap=0); m.poll(); passed()
# A scan holds a pass back and ends one under way, unwritten; the library rewritten makes the copy due again.
writes=m.writes
m.db.execute('delete from myfav'); m.call(address=due,args=(0,0,0,0),gap=0); m.word(O['SCAN_THREAD'],1); m.word(O['SCAN_DONE'],0); m.poll(); assert m.writes==writes
f=payload_syms['ratings_copy_poll']; m.word(O['SCAN_THREAD'],0); m.now+=5000; m.call(address=f,args=(0,0,0,0),gap=0); assert m.get(payload_syms['rc'])
m.word(O['SCAN_THREAD'],1); m.word(O['SCAN_DONE'],0); m.now+=1000; m.call(address=f,args=(0,0,0,0),gap=0); assert not m.get(payload_syms['rc']) and m.writes==writes
m.word(O['SCAN_DONE'],1); m.word(payload_syms['library_gen'],m.get(payload_syms['library_gen'])+1); m.poll(); assert m.writes==writes+1; passed()
# Fewer lines than the card's copy: the old one is kept as .1, so a lost table can't take the only copy.
kept=m.files[RC_FILE+'.1'].decode(); assert kept.count('\n')>m.copy_text().count('\n') and 'song\t5\t/mnt/mmc/m/a.flac' in kept; passed()
# Input holds pages back; the pass then goes on.
m.call(address=due,args=(0,0,0,0),gap=0); m.db.execute("insert into myfav(fileurl,time) values('/mnt/mmc/m/q.flac',0)"); m.now+=5000
f=payload_syms['ratings_copy_poll']; m.call(address=f,args=(0,0,0,0),gap=0); assert m.get(payload_syms['rc'])
sql=len(m.sql); m.call(address=payload_syms['ringnav_input'],args=(m.wm,m.event,0,0),gap=0); m.call(address=f,args=(0,0,0,0),gap=0); assert len(m.sql)==sql
m.poll(0); assert 'q.flac' in m.copy_text(); passed()
# A failed write leaves the copy, and no .tmp on the card.
before=m.copy_text(); m.db.execute("insert into myfav(fileurl,time) values('/mnt/mmc/m/w.flac',0)"); m.fail_write=True; writes=m.writes
m.call(address=due,args=(0,0,0,0),gap=0); m.poll(); m.fail_write=False; assert m.writes==writes and m.copy_text()==before; passed()
# A read that fails leaves the copy as it was, the connection closed.
before=m.copy_text(); writes=m.writes; m.db.execute("insert into myfav(fileurl,time) values('/mnt/mmc/m/a2.flac',0)"); m.fail='select'; closed=m.closed_db
m.call(address=due,args=(0,0,0,0),gap=0); m.poll(); assert m.writes==writes and m.copy_text()==before and m.closed_db==closed+1; m.fail=''; passed()
# So does a failed look for songtable, which isn't "no scan yet": the copy isn't cut to My Fav's alone.
m=RatingsCopyMachine(SONGS_RC,FAV_RC); m.rate([(m.key('listen_key','/mnt/mmc/m/a.flac'),3)]); m.poll(0); m.poll(); before=m.copy_text(); assert 'a.flac' in before
m.db.execute("insert into myfav(fileurl,time) values('/mnt/mmc/m/a2.flac',0)"); m.fail='select 1 from sqlite_master'; closed=m.closed_db
m.call(address=payload_syms['ratings_copy_due'],args=(0,0,0,0),gap=0); m.poll(); assert m.writes==1 and m.copy_text()==before and m.closed_db==closed+1; m.fail=''; passed()
# The longest copy stays as .1: a rating given and cleared after a lost table can't take it. A shorter copy
# whose write fails leaves the last one where it was, with no .tmp.
m=RatingsCopyMachine(SONGS_RC,FAV_RC+[(f'/mnt/mmc/m/f{i}.flac',0,'','') for i in range(3)]); m.poll(0); m.poll(); full=m.copy_text()
def rc_change(sql=''):
    if sql: m.db.execute(sql)
    m.call(address=payload_syms['ratings_copy_due'],args=(0,0,0,0),gap=0); m.poll()
rc_change('delete from myfav'); assert m.files[RC_FILE+'.1'].decode()==full and m.copy_text()==RC_HEAD+RC_END
rc_change("insert into myfav(fileurl,time) values('/mnt/mmc/m/n.flac',0)"); one=m.copy_text(); assert 'n.flac' in one
m.db.execute('delete from myfav'); m.fail_write=True; rc_change(); m.fail_write=False
assert m.copy_text()==one and m.files[RC_FILE+'.1'].decode()==full and RC_FILE+'.tmp' not in m.files
rc_change(); assert m.copy_text()==RC_HEAD+RC_END and m.files[RC_FILE+'.1'].decode()==full; passed()
# Out of memory ends the pass with the last copy kept, not one with rows missing.
long=[(f'/mnt/mmc/{"x"*1000}/{i}.flac',0,'','') for i in range(80)]
m=RatingsCopyMachine(SONGS_RC,long); m.poll(0); m.files[RC_FILE]=b'kept\n'; m.fail_realloc=True; m.poll(); assert m.files[RC_FILE]==b'kept\n' and m.writes==0
m.fail_realloc=False; m.call(address=payload_syms['ratings_copy_due'],args=(0,0,0,0),gap=0); m.poll(); assert m.copy_text().count('\n')==84; passed()
# No scan yet, so no songtable: My Fav's alone still get their copy.
m=RatingsCopyMachine([],FAV_RC); m.db.execute('drop table songtable'); m.poll(0); m.poll()
assert m.copy_text()==RC_HEAD+'song\t5\t/mnt/mmc/m/fav.flac\t\n'+RC_END and m.closed_db==1; passed()
# A library past a page: every page is read, and a pass stops at the last rated found.
many=[(f'/mnt/mmc/l/{i}.flac',0,'','') for i in range(200)]
m=RatingsCopyMachine(many); m.rate([(m.key('listen_key','/mnt/mmc/l/100.flac'),4)]); m.poll(0); m.poll()
assert m.copy_text()==RC_HEAD+'song\t4\t/mnt/mmc/l/100.flac\t\n'+RC_END and not [q for q in m.sql if 'id>128' in q]; passed()
# Full-date tags belong to their year; normalize each track before picking the album's latest.
dates=[('Dates','Artist','','/mnt/mmc/music/d1.flac',20220510),
       ('Dates','Artist','','/mnt/mmc/music/d2.flac',2023),
       ('ISO','Artist','','/mnt/mmc/music/i.flac','2021-05-10'),
       ('Month','Artist','','/mnt/mmc/music/m.flac',202004),
       ('Bad','Artist','','/mnt/mmc/music/b.flac','unknown')]
m=EraMachine(dates); assert m.open_era()==['Era','2020s','3 albums']
assert m.decade(0)==['2020s','Play All','3 albums','Shuffle','Every song, shuffled',
                     'Month','Artist \u2022 2020','ISO','Artist \u2022 2021','Dates','Artist \u2022 2023']; passed()
# Play All plays the decade's albums from the first song, each in album order; an album opens its tracks in Coverflow.
def era_track(m,album,aa,*t):
    r=track(m,*t); m.word(r+O['REC_ALBUM'],m.string(album)); m.word(r+O['REC_ALBUM_ARTIST'],m.string(aa)); return r
m=EraPlay(ERA_SONGS); m.by_album={'Alpha':[era_track(m,'Alpha','','a1','/mnt/mmc/m/a/1.mp3',1,1)],
                              'Beta':[era_track(m,'Beta','Beta Band','b2','/mnt/mmc/m/b/2.mp3',1,2),era_track(m,'Beta','Beta Band','b1','/mnt/mmc/m/b/1.mp3',1,1)]}
m.open_era(); m.decade(1); albums=m.page
row=lambda i: m.handler(m.nodes[m.find('scroll_view',albums)]['children'][i],O['EVT_CLICK'])
f,ctx=row(0); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert m.plays[-1][2:]==(0,0xf001,2) and m.play_names==['a1','b1','b2']; passed()
f,ctx=row(3); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.page=m.top
assert m.nodes[m.top]['name']=='coverflow_page' and m.texts()[:3]==['Beta','b1','b2']; passed()
# Shuffle plays the decade's songs alone: the records stock's select * fill makes of its one query's rows (the fill
# stands in here, each row's id naming its record), the library itself never loaded.
paths=('/mnt/mmc/Music/z4dmr4cvs8lw.flac','/mnt/mmc/Music/mhf1gqxzbiuf.flac')
m=EraFill([('Old','Artist','Artist',paths[0],1990),('New','Artist','Artist',paths[1],2020)])
m.found=[m.song('old'),m.song('new')]
for ident,(r,path) in enumerate(zip(m.found,paths),1):
    m.word(r+O['REC_ID'],ident); m.word(r+O['REC_PATH'],m.string(path))
m.open_era(); m.decade(0)
f,ctx=m.handler(m.nodes[m.find('scroll_view')]['children'][1],O['EVT_CLICK'])
m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert m.play_names==['old'] and m.names(m.get(syms['tools_pdeq_directory']))==['staged']; passed()
m=EraMachine(); top=m.top; assert m.open_era() is not None and m.top==top and m.toasts[-1][3]=='No dated albums yet'; passed()
m=EraMachine([s for s in ERA_SONGS if s[4]==0]); top=m.top; m.open_era(); assert m.top==top and m.toasts[-1][3]=='No dated albums yet'; passed()
