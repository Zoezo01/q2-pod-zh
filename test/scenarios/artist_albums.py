"""An artist's albums: the grid and its toolbar, membership, the MIPS query path, cover jobs and readiness,
scroll end, row opens, Cover Flow handoff, Return after touch and page slides."""
from q2emu import *

# Artist albums: Grid shows the artist page's hidden stock toolbar (its multi-select) on either
# tab, the tabs moved down under it; other modes, pages or a toolbar already up stay as they are.
for on,tab,page,up in ((0,1,'artistinfo_page',0),(0,0,'artistinfo_page',0),(1,1,'artistinfo_page',0),
                       (2,1,'artistinfo_page',0),(0,1,'localclass_page',0),(0,1,'artistinfo_page',1)):
    m=ArtistCoverflow(page='localclass_page',cls=0xff01,rows=1); m.handed=[]; m.found=[]
    m.config['ARTISTCF']=str(on); m.artist_page(page)
    album=m.node('list_view','list_view_album'); pages=m.node('pages','pages_artistinfo',[album])
    bar=m.node('tab_control','tab_control',[pages]); nav=m.node('view','view_navbar',visible=up)
    m.nodes[nav]['enable']=up; m.nodes[m.top]['children']+=[nav,bar]
    geo=lambda w:[m.get(w+O[o]) for o in ('W_X','W_Y','W_W','W_H')]
    for w,g in ((nav,(0,0,375,50)),(bar,(0,0,375,290)),(pages,(0,40,375,250)),(album,(0,0,375,250))):
        for o,v in zip(('W_X','W_Y','W_W','W_H'),g): m.word(w+O[o],v)
    m.call(address=HOOKS['load_localartist_list'][0],args=(tab,0,0,0),gap=0)
    want=not on and page=='artistinfo_page' and not up
    assert bool(m.nodes[nav]['visible'])==bool(want or up) and bool(m.nodes[nav]['enable'])==bool(want or up),(on,tab,page,up)
    assert geo(bar)==([0,50,375,240] if want else [0,0,375,290]) and geo(album)[3]==(200 if want else 250),(on,tab,page,up)
    assert m.nodes[pages].get('self_layout')==(('0','40','100%','200') if want else None),(on,tab,page,up)
    passed()
# Same-named albums by other artists stay out, in both artist modes. Membership follows
# the artist's songs, so a guest artist and multiple albums of one name work too.
for mode in (0,1):
    m=ArtistCoverflow(page='localclass_page',cls=0xff01,rows=1); m.handed=[]; m.config['ARTISTCF']='1'
    m.word(syms['artist_type'],mode)
    m.u.mem_write(syms['g_local_classinfo_save']+0x10d,b'Artist\0')
    m.word(m.row(0)+O['REC_ARTIST'],m.string('Guest singer'))  # selected album artist comes from page context
    m.split=[m.song(name) for name in ('Selected','Other','Guest')]
    for r in m.split:
        m.word(r+O['REC_ALBUM_ARTIST'],m.get(r+O['REC_NAME']))
    m.found=[m.split[0],m.split[2],m.split[0]]  # duplicates must not create extra cards
    staging=m.names(m.get(syms['tools_pdeq_directory'])); m.artist_page('artistinfo_page')
    assert m.call(address=HOOKS['load_localartist_list'][0],args=(1,0,0,0),gap=0)==1
    assert m.query[:2]==(('getMusicByAlbumArtist' if mode else 'getMusicBySonger'),'Artist')
    assert m.names(m.get(syms['tools_pdeq_directory']))==staging
    m.advance(0)
    assert m.covers==['Selected','Guest'] and m.handed==[2],(mode,m.covers)
    assert m.names(m.get(syms['p_deque_showlist']))==['Row 0']  # the Library grid stays intact
    passed()
# No albums in the selected artist query leaves the grid rather than opening an empty Coverflow.
m=ArtistCoverflow(page='localclass_page',cls=0xff01,rows=1); m.handed=[]; m.config['ARTISTCF']='1'; m.found=[]
m.artist_page('artistinfo_page'); m.call(address=HOOKS['load_localartist_list'][0],args=(1,0,0,0),gap=0)
m.advance(0)
assert m.handed==[0] and m.shown(); passed()  # coverflow_artist rejects the empty list (test/coverflow.py)
# Cover Flow's read of the artist's songs, all MIPS: stock's getMusicBySonger or getMusicByAlbumArtist (its quote
# doubling, its SQL) calls toolsQueryDbTable, library_query adds the guests' term and their row maker
# (coverflow_guest_row), and SQLite runs that SQL over a songtable whose select * rows go to that maker, which hands
# the artist's own to stock's (db_song_row_callback, 0x509ed8) and a song that credits it into the guests.
COLS=('id','filename','fileurl','album','songer','style','name','composer','albumsonger','year','track','cd_num',
      'time','time_end','time_create','Initial','bitdepth','samprate')  # songtable's, select *'s order
class GuestMachine(QueueMachine):
    tramp=int(manifest['patch_symbols']['stock_dbquery_trampoline'],16)
    def __init__(self,rows):
        super().__init__(rows=0); self.sent=[]
        for n in ('getMusicBySonger','getMusicByAlbumArtist','db_song_row_callback','toolsQueryDbTable'): self.handlers.pop(syms[n])
        self.word(0xa3f74c,0x1000014); self.handlers[0x1000014]='g:malloc'  # malloc's GOT slot, lazy-bound
        self.handlers[syms['strcpy@GLIBC_2.0']]='g:strcpy'; self.handlers[syms['sprintf@GLIBC_2.0']]='g:sprintf'
        self.db=sqlite3.connect(':memory:'); self.db.execute(f'create table songtable({",".join(COLS)})')
        self.db.executemany(f'insert into songtable({",".join(COLS)}) values({",".join("?"*len(COLS))})',
                            [tuple(r.get(k,'') for k in COLS) for r in rows])
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b,c,d=[u.reg_read(r) for r in REGS]
        if address==self.tramp:  # stock's toolsQueryDbTable body: sqlite3_exec's rows to the callback it was given
            self.sent.append((self.text(b),c)); found=self.db.execute(self.text(b)).fetchall()
            for row in found:
                argv=self.alloc(4*len(row))
                for i,v in enumerate(row): self.word(argv+4*i,self.string(str(v)))
                self.nested(c,0,len(row),argv,0)
            self.returns(len(found)); return
        if not name.startswith('g:'): return super().hook(u,address,size,unused)
        if name=='g:malloc': ret=self.alloc((a+3)&~3)
        elif name=='g:strcpy': u.mem_write(a,self.raw(b)+b'\0'); ret=a
        else: v=iter((c,d)); u.mem_write(a,re.sub('%s',lambda _:self.text(next(v)),self.text(b)).encode()+b'\0'); ret=a
        self.returns(ret)
def guest_read(name,mode,rows):
    m=GuestMachine(rows); m.word(syms['artist_type'],mode)
    info=syms['g_local_classinfo_save']; m.byte(info+0xa,0); m.u.mem_write(info+0x10d,name.encode()+b'\0')
    out=m.alloc(4); m.word(out,0)
    songs=m.call(address=payload_syms['coverflow_artist_songs'],args=(payload_syms['artist_songs'],info+0x10d,out,0),gap=0)
    [(sql,row)]=m.sent; assert row==payload_syms['coverflow_guest_row'],sql
    assert m.get(payload_syms['cf_guests_where'])==0 and m.get(payload_syms['library_music'])==0  # put back
    return sql,m.names(songs),m.names(m.get(out))
ROWS=[dict(id=1,filename='own.flac',fileurl='/mnt/mmc/Music/Queen/own.flac',album='Opera',songer='Queen',albumsonger='Queen'),
      dict(id=2,filename='ost.flac',fileurl='/mnt/mmc/Music/OST/ost.flac',album='Highlander',songer='Queen',albumsonger='Various Artists'),
      dict(id=3,filename='duet.flac',fileurl='/mnt/mmc/Music/Bowie/duet.flac',album='Duets',songer='David Bowie & Queen',albumsonger='David Bowie'),
      dict(id=4,filename='feat.flac',fileurl='/mnt/mmc/Music/Queen/feat.flac',album='Hot Space',songer='Queen feat. David Bowie',albumsonger='Queen'),
      dict(id=5,filename='latifah.flac',fileurl='/mnt/mmc/Music/QL/latifah.flac',album='Black Reign',songer='Queen Latifah',albumsonger='Queen Latifah'),
      dict(id=6,filename='qr.flac',fileurl='/mnt/mmc/Music/QR/qr.flac',album='Empire',songer='Queensryche',albumsonger='Queensryche'),
      dict(id=7,filename='book.mp3',fileurl='/mnt/mmc/Audiobooks/Q/book.mp3',album='Story',songer='Queen & Narrator',albumsonger='Narrator')]
for mode,own,guests in ((0,['own.flac','ost.flac'],['duet.flac','feat.flac']),(1,['own.flac','feat.flac'],['ost.flac','duet.flac'])):
    sql,mine,theirs=guest_read('Queen',mode,ROWS)
    assert " or (songer like '%Queen%' and ' '||lower(songer)||' ' glob '*[^a-z0-9]queen[^a-z0-9]*')" in sql,sql
    assert mine==own and theirs==guests,(mode,mine,theirs); passed()
# A quote in the name: stock's where doubles it (toolsReplceQuote), and so does the guests' term.
sql,mine,theirs=guest_read("Guns N' Roses",0,[dict(id=1,filename='own.flac',fileurl='/mnt/mmc/Music/G/own.flac',songer="Guns N' Roses"),
                                             dict(id=2,filename='feat.flac',fileurl='/mnt/mmc/Music/S/feat.flac',songer="Slash, Guns N' Roses")])
assert "songer like 'Guns N'' Roses' or (songer like '%Guns N'' Roses%'" in sql and mine==['own.flac'] and theirs==['feat.flac'],(sql,mine,theirs); passed()
# A name from SyncLink's phone, of any length, through stock's own lookups: one that fits its field reaches the query
# whole, a longer one is no name, and either way the lookup returns to its caller with the caller's registers.
class NameMachine(GuestMachine):
    LOOKUPS={'getMusicBySonger':(300,1),'getMusicByAlbumArtist':(300,1),'getMusicByComposer':(300,1),'getMusicByGenre':(300,1),'getMusicByAlbum':(300,1),
             'getMusicByAlbumAndSonger':(300,2),'getMusicByAlbumAndAlbumSonger':(300,2),'getMusicByAlbumAndComposer':(300,2),'getMusicByAlbumAndGenre':(300,2)}
    def __init__(self):
        super().__init__([])
        for n in self.LOOKUPS: self.handlers.pop(syms[n],None)
        self.handlers[syms['toolsQueryDbTable']]='name:query'
    def hook(self,u,address,size,unused):
        if self.handlers.get(address)=='name:query': self.sent.append(self.text(u.reg_read(UC_MIPS_REG_A1))); return self.returns(0)
        if self.handlers.get(address)=='g:sprintf':
            a,b,c,d=[u.reg_read(r) for r in REGS]; v=iter((c,d,self.get(u.reg_read(UC_MIPS_REG_SP)+16)))
            u.mem_write(a,re.sub('%s',lambda _:self.text(next(v)),self.text(b)).encode()+b'\0'); return self.returns(a)
        return super().hook(u,address,size,unused)
def looked_up(name,args):
    m=NameMachine()
    m.call(address=syms[name],args=(*[m.string(a) for a in args],*[0]*(4-len(args))),gap=0)
    [sql]=m.sent; return sql
for name,(cap,n) in NameMachine.LOOKUPS.items():
    for size in (1,cap-1): assert looked_up(name,['Q'*size]*n).count('Q'*size)==n; passed()
    for size in (cap,cap+80,4000): assert 'Q' not in looked_up(name,['Q'*size]*n); passed()  # the machine's call checks the caller's registers
# A local art job that finishes after a list rebuild must not mark the new row ready.
# Run the worker's real completion call site, including its stack-buffer argument, then stock's
# readiness check (used by the renderer and by the request queue to skip completed covers).

m=CoverQueueMachine()
def cover_requests(start,big):
    name='local_albumcover_task' if big else 'local_albumsmallcover_task'
    m.call(address=syms[name],args=(start,9,0,0),gap=0)
    return [row for row,kind,size in m.pending if kind==0 and size==big]
def cover_ready(row,big):
    return m.call(address=syms['check_albumcover_flag'],args=(row,big,0,0),gap=0)
def cover_done(row,big,key):
    sp=0x7000d000
    m.u.mem_write(sp+0x1688,key.encode()+b'\0')
    m.word(sp+0x1828,row); m.word(sp+0x1830,big); m.word(sp+0x18,0xa40120)
    m.u.reg_write(UC_MIPS_REG_SP,sp); m.u.reg_write(UC_MIPS_REG_GP,0xa40120)
    m.u.emu_start(0x4f8d58,0x4f8d68,count=m.budget)
    assert m.u.reg_read(UC_MIPS_REG_PC)==0x4f8d68
for visit in range(5):
    keys=[f'Artist {visit} album {i}' for i in range(12)]
    covers=[]
    for key in keys:
        c=m.alloc(0x60); m.word(c+4,m.string(key)); covers.append(c)
    m.word(syms['pdeq_albumcoverlist'],m.deque(covers))
    if visit==0:
        fixed=bytes(m.u.mem_read(0x4f8d5c,8))
        m.u.mem_write(0x4f8d5c,struct.pack('<II',0x8f99b76c,0x0411ff44))
        m.u.ctl_remove_cache(0x4f8d58,0x4f8d68)
        cover_done(11,1,'previous artist')
        assert cover_ready(11,1)==1  # stock falsely completes the last album
        assert cover_requests(9,1)==[9,10]  # scrolling cannot request its missing art
        m.byte(m.items(m.get(syms['pdeq_albumcoverlist']))[11]+1,0)
        m.u.mem_write(0x4f8d5c,fixed)
        m.u.ctl_remove_cache(0x4f8d58,0x4f8d68)
    for row in (0,8,9,11):  # first screen, scroll boundary and last album
        for big in (0,1):
            cover_done(row,big,f'Artist {visit-1} album {row}')
            assert cover_ready(row,big)==0, (visit,row,big)
            assert row in cover_requests(row//9*9,big), (visit,row,big)
            cover_done(row,big,keys[row])
            assert cover_ready(row,big)==1, (visit,row,big)
            assert row not in cover_requests(row//9*9,big), (visit,row,big)
    for row in (-1,12): cover_done(row,1,'gone')
# The folder-cover path (0x4f9d9c) reaches the same completion call with its own copied key, not
# whatever its last call left in a2.
def folder_done(row,key,a2):
    sp=0x7000d000
    m.u.mem_write(sp+0x1688,key.encode()+b'\0'); m.word(sp+0x1828,row); m.word(sp+0x18,0xa40120)
    m.u.reg_write(UC_MIPS_REG_SP,sp); m.u.reg_write(UC_MIPS_REG_GP,0xa40120)
    m.u.reg_write(UC_MIPS_REG_S2,1); m.u.reg_write(UC_MIPS_REG_A2,m.string(a2))
    m.u.emu_start(0x4f9d94,0x4f8d68,count=m.budget)
    assert m.u.reg_read(UC_MIPS_REG_PC)==0x4f8d68
for key,a2,ready in ((keys[3],'left over',1),('previous folder',keys[3],0)):
    m.byte(m.items(m.get(syms['pdeq_albumcoverlist']))[3],0)
    folder_done(3,key,a2); assert cover_ready(3,0)==ready, (key,a2)
passed()
# Scrolling never leaves the shared cover worker paused (albumcover_taskstate 2): stock resumed it only
# when scroll end saw a new first row, so a wheel tick or a return to a scrolled grid stopped every
# grid's art. An artist's albums scroll end takes rows as 160 px, three a row, not 256.

m=ScrollEndMachine(); m.mock('widget_lookup','widget_get_prop_int')
for pause in (0x4acfa0,0x4a3a80):  # an artist's albums, Library Albums
    m.word(syms['albumcover_taskstate'],1)
    m.call(address=pause,args=(0,0,0,0),gap=0); assert m.get(syms['albumcover_taskstate'])==1, hex(pause)
covers=[]
for i in range(30):
    c=m.alloc(0x60); m.word(c+4,m.string(f'album {i}')); covers.append(c)
m.word(syms['pdeq_albumcoverlist'],m.deque(covers))
view=m.node('scroll_view','scroll_view_album',yoffset=800); win=m.node('window','artistinfo_page',[view])
m.word(0xa40c1c,1); m.word(0xa40c20,0)  # the Albums tab; its last requested first row
for tick in range(2):  # the second, at the same offset, requests nothing and leaves the worker running
    m.pending.clear(); m.call(address=0x4b0b94,args=(win,0,0,0),gap=0)
    assert [row for row,kind,size in m.pending]==([] if tick else list(range(15,24))), m.pending
    assert m.get(0xa40c20)==15 and m.get(syms['albumcover_taskstate'])==1
passed()
# A row opens its name's songs (0xff10, getMusicByAlbum): only its own album's stay.
m=ClassMachine(page='album_page',cls=0xf003,rows=2); m.word(m.row(1)+O['REC_PATH'],m.string('/q/Row 1'))
assert m.call(address=HOOKS['load_album_detaillist'][0],args=(0xf003,m.song('Album'),0,0),gap=0)==1
assert m.names(m.get(syms['p_deque_showlist']))==['Row 0'] and ('stock_localclass',0xff10,0,0) in m.calls; passed()

# Coverflow (docs/internals.md): the Home card, the runtime coverflow_page over a stock slide_menu,
# the tracks query and handoff. The art thread itself runs on the host (test/coverflow.py).

cards=[c[2]['name'] for c in decode((B/'ui'/HOME_PAGE).read_bytes())[3][1][3][0][3]]  # list_view_home's scroll_view's rows
assert len(cards)==8 and cards[2]=='btn_coverflow', cards

assert struct.unpack_from('<I',demo,fileoff(demo,home_hook[0]))[0]==j(payload_syms['coverflow_home'])
passed()

# Return is a button too: after a touch, the page it goes back to shows its selection again.
m=Machine(); w,es=m.page_list(3); m.paint(w); m.touch(); m.paint(w,gap=0); assert not m.drawn()
assert m.call(O['KEY_RETURN'])==0; m.advance(0); m.paint(w,gap=0); assert m.drawn(); passed()

# Page slides (navigation.c slides()): the page under a sliding top window draws the row it holds; no load, recall or scroll.

m,w,w2=under_slide(); m.paint(w,gap=0)
assert m.drawn() and m.sel()[1]==48-m.get(w+O['SCROLL_Y']) and m.selected(w)==1 and not m.moved(); passed()
m,w,w2=under_slide(''); m.paint(w,gap=0); assert not m.drawn(); passed()  # under a page that does not slide
# Touch mode hides it there too, until a Return by button, which shows the page behind its row
# while the closing page keeps hiding its own.
m,w,w2=under_slide(); m.paint(w2); m.touch(); m.paint(w,gap=0); assert not m.drawn()
assert m.call(O['KEY_RETURN'])==0; m.paint(w,gap=0); assert m.drawn()
m.paint(w2,gap=0); assert not m.drawn(); passed()
