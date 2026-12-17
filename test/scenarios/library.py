"""The Library: song dates, Artists rows, sorts, the boot resume, refusals and empty class lists."""
from q2emu import *

# A song's date (toolsGetFileCreateTime) is the card's creation stamp from statx, which reads never
# move (#170, #188); stock's own date stands in without one: a failed call, no btime or a zero stamp.
for btime,mask,error,expect in ((1700000000,0x800,0,1700000000),(1700000000,0x7ff,0,0),(0,0x800,0,0),(1700000000,0x800,2,0)):
    m=Machine(); m.handlers[HOOKS['toolsGetFileCreateTime'][0]+12]='stock_created'; seen=[]
    def statx(u,interrupt,unused):
        a,b,c,d=[u.reg_read(r) for r in REGS]; buf=m.get(u.reg_read(UC_MIPS_REG_SP)+16)  # o32's fifth argument
        seen.append((u.reg_read(UC_MIPS_REG_V0),a,m.text(b),c,d))
        if error: u.reg_write(UC_MIPS_REG_A3,1); u.reg_write(UC_MIPS_REG_V0,error); return
        u.mem_write(buf,bytes(256)); u.mem_write(buf,struct.pack('<I',mask)); u.mem_write(buf+80,struct.pack('<Q',btime))  # the kernel writes all 256
        u.reg_write(UC_MIPS_REG_A3,0); u.reg_write(UC_MIPS_REG_V0,0)
    m.u.hook_add(UC_HOOK_INTR,statx); path=m.string('/m/a.flac')
    assert m.call(address=payload_syms['ringnav_file_created'],args=(path,0,0,0),gap=0)==expect
    assert seen==[(4366,0xffffff9c,'/m/a.flac',0,0x800)] and [c[1] for c in m.calls if c[0]=='stock_created']==([] if expect else [path]); passed()
# Library Artists rows hide the head picture (CLASS_ICON); Composers and Genres, sharing the rebound
# rows, show theirs again through stock's setter.
from build import CLASS_ICON
assert struct.unpack_from('<I',demo,fileoff(demo,CLASS_ICON))[0]==jal(payload_syms['ringnav_class_icon'])
m=Machine(); m.mock('class_icon'); icon=m.node('image','img_icon'); row=m.node('view','',[icon])
for cls,shown in ((0xf004,0),(0xf006,1),(0xf005,1),(0xf004,0)):
    m.word(syms['g_class_type'],cls); m.calls=[]
    m.call(address=payload_syms['ringnav_class_icon'],args=(row,3,0,0),gap=0)
    assert m.nodes[icon]['visible']==shown and [c[1:3] for c in m.calls if c[0]=='class_icon']==([(row,3)] if shown else [])
passed()
# An album's songs in stock's rows take their disc captions (discs.c) through DISC_ROWS' two calls.
from build import DISC_ROWS
for address,_,name in DISC_ROWS: assert struct.unpack_from('<I',demo,fileoff(demo,address))[0]==jal(payload_syms[name]),hex(address)
# A song with no artist tag (an empty REC_ARTIST): Classic's second line is empty, under Row Art On and Off, and a rebound
# row loses the last song's artist; a record that says Unknown reads so. Classic keeps stock's "Unknown Artist".
from build import SONG_UNKNOWN_CALL
assert struct.unpack_from('<I',demo,fileoff(demo,SONG_UNKNOWN_CALL))[0]==jal(payload_syms['ringnav_song_unknown'])

for boot,want in ((lambda k:classic_light_boot(k,'1'),''),(lambda k:classic_light_boot(k,'0'),''),(lambda k:k.config.update(THEME='1'),'Unknown Artist')):
    m=SongBindMachine(); boot(m); m.formats=[]; m.handlers[syms['getFormatString']]='b:format'
    m.mock('deque_at','tk_snprintf','widget_set_text_utf8','widget_use_style','file_is_playing','toolsTrimLeft','toolsTrimRight')
    title,meta,badge=(m.node('hscroll_label','scrlabel_name'),m.node('hscroll_label','scrlabel_artist'),m.node('image','img_pic'))
    view_info=m.node('view','view_info',[title,meta,badge]); button=m.node('button','',[view_info]); m.row_record=m.alloc(0x80)
    m.mock('list_get_img_pic'); m.word(m.row_record+8,m.string('Song')); m.word(m.row_record+12,m.string('/mnt/mmc/x.flac')); m.word(m.row_record+0x48,1)
    for artist,text in (('Mac Quayle','Mac Quayle'),('',want),('Unknown','Unknown'),('',want)):
        m.word(m.row_record+0x18,m.string(artist))
        rc=m.call(address=0x4ab378,args=(button,0,0,0)); assert rc==0,(rc,artist,[c[:2] for c in m.calls][-6:])
        assert m.nodes[meta].get('text')==text,(artist,m.nodes[meta].get('text'),want)
    assert m.formats==(['Unknown Artist']*2 if want else []),m.formats
passed()
# Library sorts: both name comparators skip a leading article (their entries' hooks here; stock's own bodies, on the
# patched trim calls, in scenarios/name_sort.py).
from build import SORT_TRIMS
for a in SORT_TRIMS: assert struct.unpack_from('<I',demo,fileoff(demo,a))[0]==jal(payload_syms['ringnav_sort_key'])

m=SortMachine()
def sort_rec(name):
    r=m.alloc(0x60); m.word(r+0x10,m.string(name)); m.word(r+8,m.string(name+'.flac')); return r
def ordered(names,cmp):
    out=m.alloc(4)
    def less(x,y):  # the comparator stores x < y
        m.call(address=cmp,args=(x,y,out,0),gap=0,count=2_000_000); return m.get(out)
    rs={sort_rec(n):n for n in names}
    return [rs[r] for r in sorted(rs,key=cmp_to_key(lambda x,y: -1 if less(x,y) else 1 if less(y,x) else 0))]
names=['Daft Punk','The Cure','Coldplay','Them Crooked Vultures','A Tribe Called Quest','Anthrax','The','an Orchestra','Toto']
for cmp in (0x5d1120,0x5d0808):
    assert ordered(names,cmp)==['Anthrax','Coldplay','The Cure','Daft Punk','an Orchestra','The','Them Crooked Vultures','Toto','A Tribe Called Quest'],ordered(names,cmp)
    passed()
    cjk=['안녕하세요','你好','𠮷野','さくら','世界','가나다','アイドル','あいしてる','月亮','사랑해','你好呀','你好A']
    mixed=['Zebra',*cjk,'apple','Blue Sky']
    assert ordered(mixed,cmp)==['apple','Blue Sky','Zebra',*sorted(cjk)],ordered(mixed,cmp)
    # Check the callback's word result, not just its low byte, and the filename fallback.
    out=m.alloc(4); a=sort_rec(''); m.word(a+8,m.string('你好.flac')); b=sort_rec('Zebra')
    for x,y,want in ((a,b,0),(b,a,1),(a,a,0)):
        m.word(out,0xffffffff)
        m.call(address=cmp,args=(x,y,out,0),gap=0,count=2_000_000)
        assert m.get(out)==want
    passed()
key=lambda t: (m.u.mem_write(0x1100000,t.encode()+b'\0'), m.call(address=payload_syms['ringnav_sort_key'],args=(0x1100000,0,0,0),gap=0), m.text(0x1100000))[2]
assert [key(t) for t in ('  The Cure','THE CURE','The ','The  Cure','A','An ','Ant','周杰伦','The 周杰伦')]==['Cure','CURE','The ','The  Cure','A','An ','Ant','周杰伦','周杰伦']; passed()
# iPod boots to Home: home_page_init's memory-play resume, run from its stock context build, starts
# the restored queue paused (mode 3) through player_start as playing_page_init would, and opens no
# page; a 0xff class starts nothing, as the page's init. Car mode (mode 2) opens Now Playing as stock.
boot=payload_syms['ringnav_boot']
assert struct.unpack_from('<I',demo,fileoff(demo,0x5387f8))[0]==jal(boot)
for car,cls,want in ((0,1,[(0x5550,4,1,3)]),(0,0xff,[]),(1,0xf003,[])):
    m=Machine(); m.word(syms['g_memory_info'],cls); m.byte(syms['g_carmode'],car)
    m.u.reg_write(UC_MIPS_REG_GP,0xa40120); m.u.reg_write(UC_MIPS_REG_SP,0x7000f000)
    m.u.reg_write(UC_MIPS_REG_S0,0x5550); m.u.reg_write(UC_MIPS_REG_S1,4)
    # Require Output on: stock's test ahead of the resume (0x538744) skipped it, whatever was connected; it
    # falls through to Memory Playback's own test now (0x538754), and the context's build runs as with it off.
    m.byte(syms['g_block_withoutphone_flag'],1); m.u.emu_start(0x538744,0x538758,count=10)
    assert 0x538750<=m.u.reg_read(UC_MIPS_REG_PC)<0x53875c  # not 0x538840, past the resume
    m.u.emu_start(0x5387c4,0x538800,count=1000)
    nav=[c for c in m.calls if c[0]=='navigator_to_with_context']
    assert m.started==want
    if car:
        assert len(nav)==1 and m.text(nav[0][1])=='playing_page' and nav[0][2]==0x7000f018
        assert [m.get(0x7000f018+4*i) for i in range(4)]==[0x5550,4,0xf003,2]
    else: assert not nav
    passed()
# Refusals leave the queue alone: a stream queue, or a row whose record changed under the menu.
m=QueueMachine(); m.word(O['MCL_TYPE'],2); assert m.run(0)=='Queue unchanged' and m.names()==['A','B','C']
m=QueueMachine(); m.press(1); m.hold(); m.release(); m.word(m.row(0)+O['REC_NAME'],m.string('other'))
m.pick(0); m.advance(0); assert m.toasts[-1][3]=='Queue unchanged' and m.names()==['A','B','C']; passed()
# Unsupported pages and states keep the stock long key: no menu, and the release is stock.
for setup,toggles in ((lambda m:m.byte(syms['g_lockscreen_pageflag'],1),1),(lambda m:m.byte(syms['g_backlight_status'],0),1),
        (lambda m:m.byte(syms['g_navbar_status'],1),1),
        (lambda m:m.word(m.surface+O['TABLE_ROWS'],7),1),(lambda m:m.word(m.row(0)+O['REC_TYPE'],4),1),
        (lambda m:setattr(m,'airplay',2),0),
        (lambda m:setattr(m,'top',m.node('window','home_page',[m.node()])),1)):
    m=QueueMachine(); setup(m); m.press(3)
    assert m.hold()==0 and len(m.stack)==1 and m.release()==toggles
    passed()
# Run stock's two page loaders. V1.39 saves 0xff03 but never calls getAlbumByGenre itself.
for genre in ('Rock',None):
    m=QueueMachine(page='localclass_page',cls=0xf006,rows=1)
    m.handlers[syms['getAlbumByGenre']]='q:getAlbumByGenre'
    m.word(m.row(0)+O['REC_GENRE'],m.string(genre or 'Unknown Genre'))
    if not genre: m.word(m.row(0)+O['REC_ID'],-1)
    m.found=[m.song('A',4),m.song('B',4)]
    m.word(m.found[1]+O['REC_ALBUM'],m.string('Blue'))
    assert m.call(address=syms['load_album_list'],args=(0xf006,m.row(0),0,0),gap=0)==2
    assert m.query[:2]==('getAlbumByGenre',genre) and m.names(m.get(syms['p_deque_showlist']))==['A','B']
    assert ('music_nagvation_title',0xff09) in [c[:2] for c in m.calls]
    m.found=[m.song('Track')]
    assert m.call(address=syms['load_album_detaillist'],args=(0xff03,m.row(1),0,0),gap=0)==1
    assert m.query==('getMusicByAlbumAndGenre','Blue',genre,0)
    passed()
# Unknown rows (docs/internals.md#unknown-rows): stock's list (here the showlist as built, its size
# returned) keeps its trailing Unknown row (id -1) only when the query its press runs finds a song;
# the staging deque is left cleared. Other rows and classes stay stock.

def unknown(cls,found,last=-1,artist=0,rows=3):
    m=ClassMachine(page='localclass_page',cls=0xf001,rows=rows); m.found=[m.song('T1')]*found; m.query=None
    m.word(syms['artist_type'],artist); m.word(syms['g_artist_type'],1-artist)
    if rows: m.word(m.row(rows-1)+O['REC_ID'],last)
    n=m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
    assert m.get(payload_syms['library_music']) == 0
    shown=m.names(m.get(syms['p_deque_showlist']))
    # Artists follow the artist page's own switch (artist_type), which stock never copied to g_artist_type
    assert n==len(shown) and m.get(syms['g_artist_type'])==artist
    if 0xf003<=cls<=0xf006:
        load=('getAllAlbum','GetAllAlbumArtist' if artist else 'getAllArtist','getAllComposer','getAllGenre')[cls-0xf003]
        dest=syms['tools_pdeq_directory' if cls==0xf003 else 'p_deque_showlist']
        assert (load,m.get(dest),1) in m.calls and not any(c[0] in ('stock_localclass','deque_assign','deque_init_copy') for c in m.calls)
    else:
        assert m.calls[0][:2]==('stock_localclass',cls)
    return shown,m.query,m.items(m.get(syms['tools_pdeq_directory']))
for cls,artist,query in ((0xf003,0,'getMusicByAlbum'),(0xf004,0,'getMusicBySonger'),(0xf004,1,'getMusicByAlbumArtist'),
                         (0xf005,0,'getMusicByComposer'),(0xf006,0,'getMusicByGenre')):
    shown,q,staging=unknown(cls,0,artist=artist)
    assert shown==['Row 0','Row 1'] and q[:2]==(query,None) and not staging, (cls,artist)
    shown,q,staging=unknown(cls,1,artist=artist)
    assert shown==['Row 0','Row 1','Row 2'] and q[:2]==(query,None) and not staging, (cls,artist); passed()
for cls,last,rows in ((0xf004,1,3),(0xff01,-1,3),(0xff10,-1,3),(0xff11,-1,3),(0xff09,-1,3),(0xf004,-1,0)):
    shown,q,_=unknown(cls,0,last=last,rows=rows)
    assert len(shown)==rows and q is None, (cls,last,rows); passed()
# The check needs one song, not all of them: its query (stock's where tag="", through the Library
# wrapper, its SQL run here) reads the first at most, and the row stays exactly when a music song
# lacks the tag. The Queue menu's query on that row still reads every one.

for cls,artist in ((0xf003,0),(0xf004,0),(0xf004,1),(0xf005,0),(0xf006,0)):
    for untagged in (0,1,2):
        m=FirstMachine(untagged,page='localclass_page',cls=0xf001,rows=3); m.word(m.row(2)+O['REC_ID'],-1)
        m.word(syms['artist_type'],artist)
        assert m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)==2+(untagged>0)
        assert m.read==[min(untagged,1)],(cls,artist,untagged,m.read)
    passed()
m=FirstMachine(2,page='localclass_page',cls=0xf004,rows=3); m.word(m.row(2)+O['REC_ID'],-1)  # the flag ends with its check
assert m.call(address=HOOKS['load_localclass_list'][0],args=(0xf004,0,0,0),gap=0)==3
m.word(m.row(0)+O['REC_ID'],-1); m.run(1)
assert m.read==[1,2],m.read; passed()
# An empty class list: its page, once the window manager marks it opened (stage 3, after the open
# animation), is force-closed from the next loop pass, then the toast says so. Until then it is
# polled (EMPTY_POLL_MS) until it opens or stops being on top, then the toast alone; a page already left, or
# another class's, keeps the toast only.
class OneSong(ClassMachine):  # the library holds a song: the probe's exec answers one row
    def hook(self,u,address,size,unused):
        if address!=syms['sqlite3_exec']: return super().hook(u,address,size,unused)
        row=u.reg_read(REGS[2]); values=self.alloc(4); self.word(values,self.string('1'))
        if row: self.nested(row,u.reg_read(REGS[3]),1,values,0)  # the connection's PRAGMAs have no callback
        self.returns(0)
def empty(cls,page,stage=O['WINDOW_STAGE_OPENED'],leave=False,shown=None,machine=ClassMachine):
    m=machine(page=page,cls=cls,rows=0); m.found=[]; m.query=None
    assert m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)==0 and len(m.timers)==1
    m.nodes[m.top]['stage']=stage
    if shown is not None: m.word(syms['g_class_type'],shown)
    if leave: m.top=m.node('window','localmusic_page')
    m.calls=[]; m.advance(0)
    return m
closes=lambda m: [c[:3] for c in m.calls if c[0]=='window_manager_close_window_force']
for cls,page in ((0xf003,'album_page'),(0xf003,'localclass_page'),(0xf004,'localclass_page'),(0xf005,'localclass_page'),(0xf006,'localclass_page')):
    m=empty(cls,page); top=m.stack[-1]
    assert closes(m)==[('window_manager_close_window_force',m.wm,top)]
    assert m.toasts==[('dialog/msginfo_dialog',1,2000,'Update Library first')] and not m.timers
    passed()
m=empty(0xf003,'album_page',stage=2)  # created, its open animation still running
assert not closes(m) and not m.toasts and len(m.timers)==1
m.advance(O['EMPTY_POLL_MS']*5); assert not m.toasts and len(m.timers)==1
m.nodes[m.top]['stage']=O['WINDOW_STAGE_OPENED']; m.calls=[]; m.advance(O['EMPTY_POLL_MS'])
assert closes(m) and m.toasts and not m.timers; passed()
m=empty(0xf003,'album_page',stage=2); m.advance(O['EMPTY_POLL_MS']*100); assert not m.toasts and len(m.timers)==1  # slow to open: still waits
m.top=m.node('window','localmusic_page'); m.calls=[]; m.advance(O['EMPTY_POLL_MS'])
assert not closes(m) and m.toasts and not m.timers; passed()  # left before it opened: the toast alone
m=empty(0xf003,'album_page',leave=True)
assert not closes(m) and m.toasts and not m.timers; passed()
m=empty(0xf004,'localclass_page',shown=0xf006,machine=OneSong)  # Genres' page on top by now: not Artists' to close; songs, so the class's word
assert not closes(m) and m.toasts==[('dialog/msginfo_dialog',1,2000,'No artists')]; passed()
# Each top-level song list reads straight into the showlist. The staging pointer comes back,
# its deque cleared as stock leaves it. A last row with id -1 stays, as for any song list.
for cls,query in ((0xf001,'getAllMusic'),(0xf002,'getAllHr'),(0xf007,'getAllRecentRecord'),
                  (0xf008,'getAllOftenRecord'),(0xf009,'getAllRecentAddRecord'),(0xf00a,'getAllFav')):
    m=SongsMachine(page='localclass_page',cls=cls,rows=3); m.found=[m.song('T1'),m.song('T2')]; m.word(syms['g_sort_flag'],2)
    m.word(m.found[-1]+O['REC_ID'],-1)
    staging=m.get(syms['tools_pdeq_directory']); m.deqs[staging][1]=[m.song('stale')]; m.calls=[]
    assert m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)==2
    assert m.names(m.get(syms['p_deque_showlist']))==['T1','T2'] and m.get(syms['tools_pdeq_directory'])==staging and not m.items(staging)
    assert (query,2 if cls==0xf001 else None,1) in m.calls and ('title',cls,['T1','T2']) in m.calls
    assert not [c for c in m.calls if c[0] in ('stock_localclass','deque_assign','deque_init_copy')]; passed()
# Songs' cover tasks: stock's albumcoverinfo_init at the page's open (0x4acf18) and both branches of
# its return (0x4ab8f8 reloads, 0x4ab9a0 keeps the list). Only the list's copy (0x5c9edc)
# allocates strings. The next clear destroys them (0x5c9788).

m=SongCoversMachine(); rows=[m.song(f'Row {i}') for i in range(3)]
for i in (0,2): m.word(rows[i]+O['REC_ALBUM'],m.string(f'Album {i}'))
m.word(rows[1]+O['REC_ALBUM'],0)  # no name: no copy
shown=m.deque(rows)
m.word(syms['p_deque_showlist'],shown)
for start,end in ((0x4acf14,0x4acf20),(0x4ab8f0,0x4ab900),(0x4ab998,0x4ab9a8)):
    m.allocations=0; m.calls=[]
    m.u.reg_write(UC_MIPS_REG_SP,0x7000f000); m.u.reg_write(UC_MIPS_REG_GP,0xa40120)
    m.u.reg_write(UC_MIPS_REG_T9,syms['albumcoverinfo_init'])
    m.u.emu_start(start,end,count=m.budget); assert m.u.reg_read(UC_MIPS_REG_PC)==end
    assert [c[0] for c in m.calls if c[0].startswith('deque_') and c[1]==shown]==['deque_size']+['deque_at']*3
    covers=m.items(m.get(syms['pdeq_albumcoverlist']))
    assert [(m.get(c+4) and m.text(m.get(c+4)),m.text(m.get(c+8))) for c in covers]==[
        ('Album 0','/p/Row 0'),(0,'/p/Row 1'),('Album 2','/p/Row 2')]
    held={m.get(c+off) for c in covers for off in (4,8)}-{0}
    assert m.live==held and m.allocations==len(held)==5
    assert all(m.get(c)==0 for c in covers)
for r in rows:
    m.byte(m.get(r+O['REC_PATH']),0)
    if m.get(r+O['REC_ALBUM']): m.byte(m.get(r+O['REC_ALBUM']),0)
assert m.text(m.get(covers[0]+4))=='Album 0' and m.text(m.get(covers[2]+8))=='/p/Row 2'
passed()
# Folder view's foldercoverinfo_init builds the same task for a folder's or a song's row, at its own push.
m=SongCoversMachine(); m.handlers.pop(syms['foldercoverinfo_init'],None)
rows=m.deque([m.song('Sub',kind=4),m.song('Song'),m.song('Skipped',kind=1)])
m.call(address=syms['foldercoverinfo_init'],args=(rows,0,0,0),gap=0)
assert [c[0] for c in m.calls if c[0].startswith('deque_') and c[1]==rows]==['deque_size']+['deque_at']*3
covers=m.items(m.get(syms['pdeq_albumcoverlist']))
assert [(m.text(m.get(c+4)),m.text(m.get(c+8))) for c in covers]==[('Sub','/p/Sub'),('Song','/p/Song')]
assert m.live=={m.get(c+off) for c in covers for off in (4,8)} and m.allocations==4
m.word(m.items(rows)[0]+O['REC_PATH'],0)
m.word(m.items(rows)[1]+O['REC_NAME'],0)
m.call(address=syms['foldercoverinfo_init'],args=(rows,0,0,0),gap=0)
covers=m.items(m.get(syms['pdeq_albumcoverlist']))
assert not m.get(covers[0]+8) and not m.get(covers[1]+4)
assert m.live=={m.get(covers[0]+4),m.get(covers[1]+8)} and m.allocations==6
for init in ('foldercoverinfo_init','albumcoverinfo_init'):
    m.call(address=syms[init],args=(m.deque([]),0,0,0),gap=0)
    assert not m.live and not m.items(m.get(syms['pdeq_albumcoverlist']))
passed()
# Every Library class and detail load scopes SQL, including empty results and failures, and
# restores an already-scoped caller. The trampoline supplies stock's displayed copies.

for cls in (*range(0xf001,0xf00c),*range(0xff01,0xff15),0xff20):
    for scoped,rows,failed in ((0,1,False),(1,0,False),(1,0,True),(0,0,True)):
        m=ScopedClassMachine(rows=rows); m.failed=failed
        m.word(payload_syms['library_music'],scoped)
        m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
        assert m.get(payload_syms['library_music'])==scoped

# Each V1.39 SQLite callback pushes a temporary stSongInfo. Run the real row copy at that
# boundary, then let SQLite reuse its text. Only the deque's strings should have been allocated.
class LibraryRowMachine(Machine):
    def __init__(self, patched):
        super().__init__(patched)
        for name in ('db_song_row_callback', 'album_row'): self.handlers.pop(syms[name])
        self.word(0xa3f74c, 0x1000014)  # malloc and free after lazy binding
        self.handlers[0x1000014] = 'row:malloc'
        self.handlers[0x1000010] = 'row:free'
        self.handlers[syms['strcpy@GLIBC_2.0']] = 'row:strcpy'
        self.handlers[syms['strdup@GLIBC_2.0']] = 'row:strdup'
        self.handlers[syms['_deque_push_back']] = 'row:push'
        self.word(syms['tools_pdeq_directory'], 42)

    def hook(self, u, address, size, unused):
        name = self.handlers.get(address, '')
        if not name.startswith('row:'): return super().hook(u, address, size, unused)
        a, b = (u.reg_read(r) for r in REGS[:2])
        result = 0
        if name in ('row:malloc', 'row:strdup'):
            result = self.alloc(a) if name == 'row:malloc' else self.string(self.text(a))
            self.duplicates += name == 'row:strdup'
            self.live.add(result)
        elif name == 'row:free':
            self.live.remove(a)
            self.frees += 1
        elif name == 'row:strcpy':
            u.mem_write(a, self.raw(b) + b'\0')
            result = a
        elif name == 'row:end':
            return u.emu_stop()
        elif name == 'row:at':
            assert (a, b) == (17, 0)
            self.lookups += 1
            result = self.source
        elif name == 'row:size':
            assert a == 42 and self.row
            result = 3
        else:
            assert a == 42 and not self.row
            self.row = self.alloc(O['REC_SIZE'])
            ok = self.alloc(4)
            self.nested(0x5ca0ec, self.row, b, ok)
            assert self.get(ok) == 1
        self.returns(result, clobber=True)

    def read(self, callback, values):
        self.live, self.row, self.frees, self.duplicates = set(), 0, 0, 0
        args = self.alloc(4 * len(values))
        strings = [self.string(v) if v is not None else 0 for v in values]
        for i, s in enumerate(strings): self.word(args + 4*i, s)
        assert self.call(address=callback, args=(0, len(values), args, 0), gap=0) == 0
        for s in strings:
            if s: self.byte(s, 0)
        return self.copied_row()

    def copied_row(self):
        if not self.row:
            assert not self.live
            return None
        words = list(struct.unpack('<22I', self.u.mem_read(self.row, O['REC_SIZE'])))
        assert sorted(self.live) == sorted(s for s in words[1:12] if s)
        words[1:12] = [self.raw(s) if s else None for s in words[1:12]]
        return words

stock_rows, new_rows = LibraryRowMachine(False), LibraryRowMachine(True)
song = ['92', 'song.flac', '/m/song.flac', 'Album', 'Éva', 'Rock', 'Title', 'Writer', 'Band',
        '20000102', '7', '2', '301', '412', '1760000000', '82', '280', '96000']
for callback, values in ((0x509ed8, song), (0x509ed8, song[:3] + [None, '', None, '歌', '', None] + song[9:]),
                         (0x50a248, ['19', 'Band']), (0x50a3b4, ['20', 'Singer']),
                         (0x50a4e8, ['21', 'Album', 'Singer', 'Genre', '/path']),
                         (0x50a6dc, ['22', 'Composer']), (0x50a810, ['23', 'Genre']),
                         (0x50a944, ['24', 'Album', 'Singer', '/path']),
                         (0x50ab70, ['25', 'Album', 'Singer', '/path', 'Band'])):
    original = stock_rows.read(callback, values)
    current = new_rows.read(callback, values)
    assert current and current == original, hex(callback)
    assert stock_rows.frees == len(stock_rows.live) and new_rows.frees == 0, hex(callback)
    assert new_rows.duplicates == len(new_rows.live)
    assert new_rows.read(callback, values[:-1]) is None
    if len(values) != 18:
        for empty in ('', None): assert new_rows.read(callback, [values[0], empty, *values[2:]]) is None
passed()

# One iteration of each stock queue builder, from the type check's deque_at to the
# loop back. Include the name/CUE or name/path match that follows the push.
def queue_row(m, begin, end, kind, sparse):
    m.live, m.row, m.frees, m.duplicates, m.lookups = set(), 0, 0, 0, 0
    m.handlers[syms['deque_at']] = 'row:at'
    m.handlers[syms['deque_size']] = 'row:size'
    m.source = m.alloc(O['REC_SIZE'])
    m.u.mem_write(m.source, struct.pack('<22I', *range(100, 122)))
    m.word(m.source + O['REC_TYPE'], kind)
    name, path, title = m.string('歌.flac'), m.string('/m/歌.flac'), m.string('Title')
    strings = [title, name, path, title] + [0 if sparse else m.string(str(i)) for i in range(7)]
    for i, value in enumerate(strings, 1): m.word(m.source + 4*i, value)
    sp, src = 0x7000e000, m.alloc(4)
    m.word(src, 17)
    m.u.mem_write(sp, b'\xff' * 3600)
    m.word(sp + 16, 0xa40120)
    m.word(sp + 24, 0xf001)
    # s1..s7, s8. Start with no selected position (-1) in s3 or s1.
    if begin == 0x5223bc: regs = (42, 0, 0xf001, 0, src, sp + 24, 0, 0)
    elif begin == 0x5250d8: regs = (-1, 42, 0, src, 0, sp + 3500, name, path)
    elif begin == 0x5299ac: regs = (-1, 0, 42, src, name, 118, 0xf001, sp + 24)
    else: regs = (0xf001, 0, -1, 42, src, name, 118, sp + 24)
    for r, value in zip(SAVED[1:], regs): m.u.reg_write(r, value)
    m.u.reg_write(UC_MIPS_REG_SP, sp)
    m.u.reg_write(UC_MIPS_REG_GP, 0xa40120)
    m.handlers[end] = 'row:end'
    m.u.emu_start(begin, 0x1000000, count=m.budget)
    assert m.u.reg_read(UC_MIPS_REG_PC) == end
    if kind == 8 and begin != 0x5223bc:
        assert m.u.reg_read(SAVED[3 if regs[2] == -1 else 1]) == 2
    for s in strings:
        if s: m.byte(s, 0)
    return m.copied_row()

for begin, end in ((0x517df8, 0x5181b4), (0x521ea4, 0x522260), (0x5223bc, 0x52273c),
                   (0x5250d8, 0x5254a4), (0x5299ac, 0x529d68)):
    for kind, sparse in ((8, False), (8, True), (4, False)):
        original = queue_row(stock_rows, begin, end, kind, sparse)
        current = queue_row(new_rows, begin, end, kind, sparse)
        assert current == original and bool(current) == (kind == 8), hex(begin)
        assert new_rows.lookups == 1 and stock_rows.lookups == 1 + (kind == 8)
        assert new_rows.frees == 0 and new_rows.duplicates == len(new_rows.live) == stock_rows.frees
passed()

# Queue assignments also replace populated rows, including the online fields
# that a SQLite song never fills. A second copy clears every other field.
m = new_rows
src, dst, ok = m.alloc(O['REC_SIZE']), m.alloc(O['REC_SIZE']), m.alloc(4)
for step in (1, 2):
    m.duplicates = m.frees = 0
    for i in range(1, 12):
        m.word(src + 4*i, m.string(f'field {i}') if i % step == 0 else 0)
    m.word(ok, 0)
    m.call(address=0x5ca0ec, args=(dst, src, ok, 0), gap=0)
    assert m.get(ok) == 1 and m.frees == (0 if step == 1 else 11)
    assert m.duplicates == len(m.live) == 11 // step
    for i in range(1, 12):
        value = m.get(dst + 4*i)
        if i % step == 0:
            assert value in m.live and m.text(value) == f'field {i}'
        else:
            assert not value
passed()
