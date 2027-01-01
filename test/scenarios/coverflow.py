"""Cover Flow: rated albums, the covers' art, the depth renderer, the letters, landing and the way back."""
from q2emu import *

# Library > Ratings > Albums: the rated albums as Coverflow, most hearts first, with the rated Sort card alone
# (Rating, Album, Artist, Year, kept), or no card with Show Action Covers off; closing it brings the library's covers
# back, with no card.
m=AlbumRateMachine(); ids=[m.aid(r) for r in m.albums]
assert ratings_albums(m)==m.top and m.toasts[-1][3]=='No rated albums yet'; passed()
data=b''.join(struct.pack('<I',(ids[i]&~7)|h) for i,h in ((0,2),(2,5))).ljust(4*O['RATE_SLOTS'],b'\0')
m=AlbumRateMachine(files={ALBUM_RATES:data}); m.config['CFCARDS']='0'; ratings_albums(m); m.page=m.top
assert len(m.nodes[m.find('slide_menu')]['children'])==2; passed()
m=AlbumRateMachine(files={ALBUM_RATES:data}); menu_page=ratings_albums(m)
m.page=m.top; m.slide=m.find('slide_menu'); assert m.page!=menu_page and m.nodes[m.page]['name']=='coverflow_page'
def shown(m,i): m.word(m.slide+O['SLIDE_INDEX'],i); f,ctx=m.handler(m.slide,O['EVT_VALUE_CHANGED']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); return m.texts()[0]
assert len(m.nodes[m.slide]['children'])==3 and [shown(m,i) for i in range(3)]==['Album 2','Album 0','Sort: Rating']
shown(m,0); assert m.menu()[3:5]==['Remove from Favourites','Rate Album  ♥♥♥♥♥']  # the cover's menu, as Coverflow's
f,ctx=m.handler(m.nodes[m.slide]['children'][2],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.advance(0)
m.slide=m.find('slide_menu'); assert [shown(m,i) for i in range(3)]==['Album 0','Album 2','Sort: Album']
assert [v for k,v in m.files.items() if k.endswith('ringnav-ratedsort')]==[struct.pack('<i',0)]; passed()
# Then Artist, Year and Most Played (saved as the library's SORT_PLAYED, 3), round again to Rating.
for want,saved in (('Sort: Artist',1),('Sort: Year',6),('Sort: Most Played',3),('Sort: Rating',5)):
    f,ctx=m.handler(m.nodes[m.slide]['children'][2],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=50_000_000); m.advance(0)
    m.slide=m.find('slide_menu'); assert shown(m,2)==want
    assert [v for k,v in m.files.items() if k.endswith('ringnav-ratedsort')]==[struct.pack('<i',saved)]
passed()
m.close(); m.stack.remove(m.page); m.top=m.stack[-1]; m.open(); assert len(m.nodes[m.slide]['children'])==3
assert shown(m,2)=='Album 2'; passed()

# Albums grids and Folder view (GRID_COVER): stock's embedded art first; ffmpeg only for an Ogg track
# stock found none in, never for an MP3 or FLAC, run with parse_cover_mutex dropped. It writes dst.ff,
# renamed onto dst only when non-empty (an empty one, left on exit 0, is removed and dst kept); waitpid
# is retried on EINTR; a miss is remembered, so the track's next row forks nothing. The Albums grid's
# call reads the folder image (toolsGetExternCover) before ffmpeg, which then never runs for it, and
# before that looks at the cover and folder images (access, fopen) with the lock dropped.
from build import GRID_COVER
for call,_,fn in GRID_COVER:
    assert struct.unpack_from('<I',demo,fileoff(demo,call))[0]==jal(payload_syms[fn])
m=GridCoverMachine()
for track,found in (('01.opus',1),('01.mp3',0),('01.flac',0),('opus',0)):
    assert m.cover(track,found=found)==found and m.seen==['toolsGetAlbumCover'],(track,m.seen)
m.files={m.dst:b'old'}
assert m.cover('01.OGG')==0 and m.seen==['toolsGetAlbumCover','calloc','pthread_mutex_unlock','fork','unlink',
                                         'pthread_mutex_lock'],m.seen  # fork refused: not a miss
assert m.cover('01.OGG')==0 and 'fork' in m.seen,m.seen  # so the next request tries again
assert m.cover('02.opus',out=b'')==0 and m.files=={m.dst:b'old'} and m.seen.count('waitpid')==2,(m.files,m.seen)
assert m.cover('02.opus',out=b'')==0 and m.seen==['toolsGetAlbumCover'],m.seen  # the miss is remembered
assert m.cover('03.opus',out=b'jpeg')==1 and m.files=={m.dst:b'jpeg'} and 'toolsGetExternCover' not in m.seen
assert m.seen.index('pthread_mutex_unlock')<m.seen.index('fork')<m.seen.index('pthread_mutex_lock')
def album_seen(m):
    names=[s for s in m.seen if s not in ('access','fopen')]
    assert names[1:3]==['pthread_mutex_unlock','pthread_mutex_lock'],m.seen  # the cover and folder images unlocked
    return names[:1]+names[3:]
assert m.cover('04.opus','coverflow_album_cover',extern=1)==1 and album_seen(m)==['toolsGetAlbumCover','toolsGetExternCover']
assert m.cover('05.opus','coverflow_album_cover',extern=0)==1 and 'fork' in m.seen
assert m.cover('06.mp3','coverflow_album_cover',extern=0)==0 and album_seen(m)==['toolsGetAlbumCover','toolsGetExternCover'],m.seen
passed()
# Stock's PNG and JPEG thumbnailers, entered at stock's own addresses as toolsGetAlbumCover enters them (HOOKS png_thumb,
# jpeg_thumb) with the embedded picture's file: one of 1024 px goes on into stock's body, 12 bytes in, with the call's
# arguments; one over it is no art and never gets there, and no ffmpeg starts here. A folder image goes on here whatever
# its size: one of stock's two picture probes (below) checked it first.
for name in ('png_thumb','jpeg_thumb'):
    for path,head,stock in (('/tmp/.tmp_picture',png_head(1024,1024),1),('/tmp/.tmp_picture',png_head(1025,1024),0),
                            ('/tmp/.tmp_picture',frame_jpeg(0xc2,16,1025),0),('/mnt/mmc/a/cover.png',png_head(1025,1024),1)):
        m=ThumbMachine({path:head}); m.handlers[HOOKS[name][0]+12]='stock_thumbnailer'
        src,dst=m.string(path),m.string('/mnt/mmc/.sldp/x0.jpg')
        assert m.call(address=HOOKS[name][0],args=(src,dst,110,110),gap=0)==0 and m.forks==0,(name,path,m.forks)
        assert [c[:3] for c in m.calls if c[0]=='stock_thumbnailer']==([('stock_thumbnailer',src,dst)] if stock else []),(name,path,m.calls)
# Stock's picture probes (HOOKS), entered at their own addresses as their callers enter them for each picture before any
# decoder: toolsGetTidalPictureInfo by toolsGetExternCover (a folder's images: Now Playing, the Albums grid, Folder view)
# and toolsTidalSpecCover (Tidal's and AirPlay's covers), toolsGetPictureInfo by toolsThumbSpecCover (Folder view's own
# folder images, online thumbnails), the lock screen's reader and Now Playing cover's. One demo would hold whole (over
# 1024 px: a PNG, or a JPEG read in passes or with one component) never gets 12 bytes in, to stock's body, and is no
# picture; another goes on there with all six arguments, or five, those past four on the stack. No ffmpeg starts here.
class ProbeMachine(ThumbMachine):
    def hook(self,u,address,size,unused):
        if self.handlers.get(address)=='stock_probe':
            sp=u.reg_read(UC_MIPS_REG_SP); self.probed.append((*[u.reg_read(r) for r in REGS],self.get(sp+16),self.get(sp+20)))
        return super().hook(u,address,size,unused)
for name,n in (('toolsGetTidalPictureInfo',6),('toolsGetPictureInfo',5)):
    probe=HOOKS[name][0]
    for path,head,stock in (('/mnt/mmc/a/cover.jpg',frame_jpeg(0xc0,4000,4000),1),('/mnt/mmc/a/folder.png',png_head(1024,1024),1),
                            ('/tmp/dirairplay/cover-1.jpg',frame_jpeg(0xc2,640,640),1),('/mnt/mmc/a/cover.jpg',frame_jpeg(0xc2,16,1025),0),
                            ('/mnt/mmc/a/cover.png',png_head(1025,1024),0),('/mnt/mmc/a/front.jpg',frame_jpeg(0xca,2000,2000),0),
                            ('/mnt/mmc/a/folder.jpg',frame_jpeg(0xc0,4000,4000)[:-14]+b'\xff\xda\x00\x08\x01'+bytes(5),0)):
        m=ProbeMachine({path:head}); m.probed=[]; m.handlers[probe+12]='stock_probe'
        src,out=m.string(path),[m.alloc(4) for _ in range(n-1)]
        assert m.call(address=probe,args=(src,*out[:3]),stack=out[3:],gap=0)==0 and m.forks==0,(name,path,m.forks)
        assert [p[:n] for p in m.probed]==([(src,*out)] if stock else []),(name,path,m.probed)
passed()
# Stock's search for a picture beside a song (toolsGetExternCover, at its own address) copies the song's file name into
# 512 bytes of its stack: a longer one comes cut (ringnav_extern_cover). It returns, having asked for the song's folder.
class NameMachine(ThumbMachine):
    def __init__(self):
        super().__init__({}); self.handlers.pop(syms['toolsGetExternCover']); self.copied=[]; self.opened=[]
        for n in ('strcpy','opendir'): self.handlers[syms[n+'@GLIBC_2.0']]='n:'+n
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b=[u.reg_read(r) for r in REGS[:2]]
        if name=='n:strcpy': text=self.text(b); self.copied.append(text); u.mem_write(a,text.encode()+b'\0'); return self.returns(a,clobber=True)
        if name=='n:opendir': self.opened.append(self.text(a)); return self.returns(0,clobber=True)
        return super().hook(u,address,size,unused)
for name in ('01 Song.mp3','n'*507+'.mp3','n'*508+'.mp3','n'*2000,'日'*170+'.flac'):
    m=NameMachine(); track='/mnt/mmc/a/'+name
    assert m.call(address=HOOKS['toolsGetExternCover'][0],args=(m.string(track),m.string('/mnt/mmc/.sldp/x0.jpg'),110,110),gap=0)==0,name[:9]
    assert [c.encode() for c in m.copied]==[name.encode()[:511]] and m.opened==['/mnt/mmc/a'],(name[:9],m.copied,m.opened)
passed()
# Folder view's folder row (coverflow_folder_cover): stock asks for each song in directory order (the order
# they were copied) until one has art; the folder's first song by name, as Folder view lists it, is tried
# first: a regular file (or one of unknown type) with the extension of stock's, whatever its case, and no
# dot file (a Mac's ._ copies). Through the walk the folder isn't listed again and its first song, without
# art, isn't tried twice; a hit ends the walk, and the next one lists the folder again. A path too long to
# keep, or with no extension, goes to stock as it is.
m=FolderCoverMachine(); A='/mnt/mmc/Музыка/Альбом'
m.scope_tree={A:[('05 Five.flac',8),('04 Four.flac',8),('cover.jpg',8),('00 Intro.mp3',8),('CD2',4),
                 ('._01 One.flac',0),('01 One.FLAC',0),('02 Two.flac',8)]}
m.art={A+'/01 One.FLAC',A+'/04 Four.flac'}
assert m.folder(A+'/05 Five.flac')==1 and m.tried==[A+'/01 One.FLAC'],m.tried
m.scope_tree[A].append(('00 Zero.flac',8)); m.art.add(A+'/00 Zero.flac')
assert m.folder(A+'/05 Five.flac')==1 and m.tried==[A+'/00 Zero.flac']  # the next walk lists again
far='/mnt/mmc/'+'x'*600+'/1.flac'; m.art.add(far)
assert m.folder(far)==1 and m.tried==[far]  # too long to keep: stock's song alone
assert m.folder('/mnt/mmc/Vol.2/notes')==0 and m.tried==['/mnt/mmc/Vol.2/notes']
m.art={A+'/04 Four.flac'}
assert m.folder(A+'/05 Five.flac')==0 and m.tried==[A+'/00 Zero.flac',A+'/05 Five.flac']
m.scope_tree[A].append(('0 New.flac',8)); m.art.add(A+'/0 New.flac')
assert m.folder(A+'/00 Zero.flac')==0 and m.tried==[]  # the same walk: not listed again, the first not tried twice
assert m.folder(A+'/04 Four.flac')==1 and m.tried==[A+'/04 Four.flac']
assert m.folder(A+'/05 Five.flac')==1 and m.tried==[A+'/0 New.flac']
m.art={'/mnt/mmc/Other/9.flac'}
assert m.folder('/mnt/mmc/Other/9.flac')==1 and m.tried==['/mnt/mmc/Other/9.flac']  # no listing: stock's song
passed()

textures=[cover_pixels(100+j) for j in range(7)]
cases=[(0,127),(16384,127),(-16384,127),(32767,127),(-32768,127),(5000,0b0111110),(0,0)]
want=host_render(textures,cases)
m=DepthMachine(); tex=m.big_alloc(7*160*160*4); m.u.mem_write(tex,b''.join(textures))
ring=m.big_alloc(60)+16; frame=m.big_alloc(4*O['CF_VIEW_W']*O['CF_VIEW_H'])  # a thumb theme's ring reaches 4 more each way
for (frac,mask),host in zip(cases,want):
    for k in range(7): m.word(ring+4*k,tex+k*160*160*4 if mask>>k&1 else 0)
    m.call(address=ps['coverflow_render'],args=(frame,O['CF_VIEW_W'],frac,ring),gap=0,count=50_000_000)
    assert bytes(m.u.mem_read(frame,len(host)))==host,(frac,mask)
    passed()

# On the page: the slide_menu spans the frame at CF_STRIDE per album, its children stay empty, and a
# paint of it draws the frame 1:1 at its origin, marked opaque; the covers around the position are
# decoded once, each load dropped at once. What is drawn is what the renderer draws for that ring.
m=DepthMachine(); page=m.open(); s=m.slide
assert len(m.frames)==1 and wbox(m,s)==(0,0,O['CF_VIEW_W'],O['CF_VIEW_H'])
stride=signed(m.get(s+O['SLIDE_SPACER']))+O['CF_VIEW_H']; assert stride==O['CF_STRIDE']
assert all('image' not in m.nodes[c] for c in m.nodes[s]['children'])
def paint(m):
    return m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.slide,m.canvas,0,0),gap=0,clear=False,count=50_000_000)
instructions=[0]
def count_block(u,address,size,unused): instructions[0]+=size//4
counter=m.u.hook_add(UC_HOOK_BLOCK,count_block,begin=BASE,end=SCRATCH-1)
paint(m); rest_cost=instructions[0]
assert len(m.draws)==1 and m.draws[0][1]==m.frames[0] and m.draws[0][2]==m.draws[0][3]==(0,0,O['CF_VIEW_W'],O['CF_VIEW_H'])
assert m.draws[0][4]&1  # BITMAP_FLAG_OPAQUE
assert struct.unpack('<H',bytes(m.u.mem_read(m.frames[0]+0xe,2)))[0]==O['LCD_BGRA8888']  # the screen's format: stock copies it, not blends
# The placeholder first (fx_open), then the ring round album 0 of three, nearest first, which repeats as
# the slide_menu wraps: 0, 1, 2, 0, 1, 2, 0 from -3, each album decoded once.
assert len(m.loads)==4 and m.loads[0]=='default_album_flow' and all(u.startswith('file://') for u in m.loads[1:]) and m.unloads==3
tex_of={u:columns(bytes(m.u.mem_read(m.pixels[u],160*160*4))) for u in m.pixels}  # 160 square: decoded as they are, by columns
ring_tex=[tex_of[m.loads[1+(i+2)%3]] for i in range(15)]  # its wide ring: album i - 7
assert host_render(ring_tex,[(0,(1<<15)-1)],still=True)[0]==m.draws[0][5]; passed()
# Classic's shelf on the page, both halves: its own frame height, its stride kept, drawn 1:1 from
# the payload as the host renders it, on the scheme's paper; Classic's own frame stays as it was.
cl_style={k:v for k,v in next(t for t in theme_builtins() if t['id']=='classic-light').items() if k.startswith('cf.')}
for light,paper in (('0',0),('1',0xff)):
    c=built_with(DepthMachine,dict(THEME='1',LIGHT=light))
    view,c.imgs=home_list(c); c.img=c.imgs[2]; c.home=c.top; c.stack=[c.top]  # as open(), from the row's own click: no list painted
    assert c.call(address=home_hook[0],args=(c.top,0,0,0),gap=0)==0
    f,ctx=c.handler(c.img,O['EVT_CLICK']); assert c.call(address=f,args=(ctx,c.event,0,0),gap=0)==0
    c.page=c.top; c.slide=cs=c.find('slide_menu'); assert wbox(c,cs)==(0,0,O['CF_VIEW_W'],cl_style['cf.view_h'])
    assert signed(c.get(cs+O['SLIDE_SPACER']))+cl_style['cf.view_h']==cl_style['cf.stride']
    paint(c); assert c.draws[0][2]==c.draws[0][3]==(0,0,O['CF_VIEW_W'],cl_style['cf.view_h'])
    frame_bytes=c.draws[0][5]; assert frame_bytes[0:3]==bytes([paper])*3
    c_tex={u:columns(bytes(c.u.mem_read(c.pixels[u],160*160*4))) for u in c.pixels}  # its ring of 15 loads nearest first: album 0, 1, 2
    assert host_render([c_tex[c.loads[1+(i+2)%3]] for i in range(15)],[(0,(1<<15)-1)],{**cl_style,'cf.radius':0},paper=0xffffff if light=='1' else None,still=True)[0]==frame_bytes  # square art
    passed()
# ... and mid-step, along coverflow.shelf.swing's path: the payload's arithmetic, the host's frames.
cases=[(16384,127),(-16384,127),(26214,127),(32767,127),(-32768,127)]
want=host_render(textures,cases,{**cl_style,'cf.radius':0},paper=0xffffff)
tex=c.big_alloc(7*160*160*4); c.u.mem_write(tex,b''.join(textures)); ring=c.big_alloc(60)+16; frame=c.big_alloc(4*O['CF_VIEW_W']*cl_style['cf.view_h'])
for k in range(7): c.word(ring+4*k,tex+k*160*160*4)
for (frac,_),host in zip(cases,want):
    c.call(address=ps['coverflow_render'],args=(frame,O['CF_VIEW_W'],frac,ring),gap=0,count=50_000_000)
    assert bytes(c.u.mem_read(frame,len(host)))==host,frac
    passed()
# A non-square cover is fitted whole and centred between black bars, not cropped (#74).
for size in ((200,100),(60,150)):
    n=DepthMachine(); n.art_size=size; n.open(); paint(n)
    tex={u:fitted(bytes(n.u.mem_read(n.pixels[u],size[0]*size[1]*4)),*size) for u in n.loads[1:]}
    tex['default_album_flow']=columns(bytes(n.u.mem_read(n.pixels['default_album_flow'],160*160*4)))
    ring_tex=[tex[n.loads[1+(i+2)%3]] for i in range(15)]
    assert host_render(ring_tex,[(0,(1<<15)-1)],still=True)[0]==n.draws[0][5],size; passed()
# A repaint in place draws again without rendering; a quarter turn renders from the live offset.
instructions[0]=0; paint(m); assert len(m.draws)==2 and instructions[0]<rest_cost//20
m.word(s+O['SLIDE_OFFSET'],-O['CF_STRIDE']//4); instructions[0]=0; paint(m); turn_cost=instructions[0]
cost_line('coverflow first paint',rest_cost); cost_line('coverflow turn frame',turn_cost)
assert m.draws[-1][5]!=m.draws[0][5] and len(m.loads)==4 and turn_cost>rest_cost//2; passed()
m.u.hook_del(counter)
m.word(s+O['SLIDE_OFFSET'],0); paint(m)
# The wheel's centre press clicks the centre child, which opens its tracks.
m.word(s+O['SLIDE_INDEX'],2); m.tracks(2)
assert m.query[:2]==('getMusicByAlbum','Album 2') and not m.nodes[m.get(s+O['W_PARENT'])]['visible']; passed()
# Closing releases the frame and the textures; allocation failure keeps the flat covers.
m.close(); assert m.destroyed==m.frames; passed()
m=Starved(); m.open(); s=m.slide
assert wbox(m,s)==(0,24,375,160) and all(m.nodes[c].get('image') for c in m.nodes[s]['children'])
paint(m); assert not m.draws; passed()

# The covers held by the thumb, every theme's (docs/internals.md#coverflow-thumb): each UI pass reads the wheel raw,
# and nothing it did with ticks is lost. test/coverflow.py has the follower's numbers on the host; here, on the
# real payload, who owns the wheel and what guards it.
CF_DEFINES={k:int(v) for k,v in re.findall(r'^#define (\w+) (\d+)',(ROOT/'patch/coverflow.h').read_text(),re.M)}  # LD_SLOTS, CF_FOLD_MS ...
def tpaint(m): m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.slide,m.canvas,0,0),gap=0,clear=False,count=50_000_000,debounce=True)
# Raw on the covers, each pass, in every theme; a turn writes the offset itself and no tick or animator is about.
# The shelf's texture pool is allocated at the open: going by letters adds the rest (below).
for theme in ('1','0','2'):
    m=built_with(DepthMachine,dict(THEME=theme),albums=9)
    m.open(); m.handlers[sleep_hook+12]='stock_sleep'; m.fresh=1
    tp(m); assert traw(m)==2 and not m.slides,theme
    assert (15+1)*160*160*4 in m.live.values(),theme  # CF_WIDE and the placeholder, whatever Fast Navigation says
    thold(m); tp(m,-30); assert toff(m)<0 and not m.slides and m.get(m.slide+O['SLIDE_ANIMATOR'])==0 and not m.get(ps['wheel_travel']),theme
    trest(m); assert toff(m)==0,theme; passed()
# wheel_raw never stays set: each way off the covers gives the wheel back at the next pass, the travel gone, the
# covers landed on what was shown (a finger on the screen lets them run down), and coming back takes it again.
for name,off,on in thumb_exits():
    m=thumb_page(); m.scheduling=0; tp(m); assert traw(m)==2,name
    thold(m); tspin(m,300,-30); assert toff(m)<0,name; m.word(ps['wheel_travel'],-99&0xffffffff)
    off(m); tp(m); assert traw(m)==0 and not m.get(ps['wheel_travel']),name
    if name=='finger':
        for _ in range(150): tp(m)
    assert toff(m)==0 and m.get(m.slide+O['SLIDE_ANIMATOR'])==0,name
    index=tindex(m); m.word(ps['wheel_travel'],-99&0xffffffff); tp(m); assert toff(m)==0 and traw(m)==0 and tindex(m)==index,name
    on(m); tp(m); assert traw(m)==2 and not m.get(ps['wheel_travel']) and tindex(m)==index,name; passed()
# Closing the page, Return's way: the wheel's back with it; the album named is the one kept.
m=thumb_page(); tp(m); thold(m); tspin(m,300,-30); shown=tcaption(m); m.close(); m.slide=0; to_other(m); tp(m); assert traw(m)==0
tp(m); assert m.get(ps['wheel_raw'])==0; passed()
# Whoever owns the wheel next keeps it: a card game's flag, left alone once the covers are gone...
m=thumb_page(); tp(m); to_other(m); tp(m); assert traw(m)==0; m.word(ps['wheel_raw'],1)
for _ in range(5): tp(m)
assert traw(m)==1; m.word(ps['wheel_raw'],0); passed()
# ... and Now Playing's lyrics, in the same pass, either way round, each writing what it decides.
m=thumb_page(); tp(m); assert traw(m)==2; page=m.page
m.handlers[playing+12]='stock_playing'; scrub_page(m=m); m.lyric_size=9; m.fail_calloc=True
rows=[m.node('label') for _ in LYRIC_ROWS]
for i,r in enumerate(rows): m.word(r+O['W_Y'],sum(LYRIC_ROWS[:i])); m.word(r+O['W_H'],LYRIC_ROWS[i])
m.lrc=m.node('scroll_view','scroll_lrc',rows); m.word(m.lrc+O['W_H'],178); m.word(m.lrc+O['VIEW_CONTENT_H'],sum(LYRIC_ROWS))
m.np=m.node('slide_view','slide_view',[m.lrc],value=1); m.nodes[m.win]['children'].append(m.np)
assert m.call(address=playing,args=(m.win,7,0,0),gap=0)==0
tp(m); assert traw(m)==1,traw(m)  # the lyrics'
for _ in range(3): tp(m)
assert traw(m)==1
m.top=page; tp(m); tp(m); assert traw(m)==2  # back, past the pass where lyric_poll lets go
for _ in range(3): tp(m)
assert traw(m)==2; m.top=m.win; tp(m); assert traw(m)==1; passed()
# Stock's lockout after Centre or Return keeps its first two tenths, as ringnav does for ticks; Return's stop;
# no frame in WHEEL_FRESH_MS: their travel moves nothing, and is gone.
for gate,clear in ((lambda m:m.byte(O['KEY_LOCKOUT'],8),lambda m:m.byte(O['KEY_LOCKOUT'],8-O['LOCKOUT_KEEP'])),
                   (lambda m:m.word(ps['wheel_mute'],1),lambda m:m.word(ps['wheel_mute'],0)),
                   (lambda m:setattr(m,'fresh',0) or m.word(ps['wheel_frame_at'],m.now-O['WHEEL_FRESH_MS']),lambda m:setattr(m,'fresh',1))):
    m=thumb_page(); tp(m); thold(m); gate(m); tp(m,-50); assert toff(m)==0 and not m.get(ps['wheel_travel']) and traw(m)==2
    clear(m); tp(m,-50); tp(m); assert toff(m)<0; passed()  # a pass on: one pass's burst is held to the cap
# A turn times the idle loop and the screen itself, and clicks once an album; the thumb holding still doesn't keep
# the screen on.
m=thumb_page(); tp(m); thold(m); m.calls=[]
for _ in range(20*3): tp(m,-2,ms=60)
assert len(did(m,'reset_poweroptions_timer'))>=20*3-2 and len(did(m,'buzzeer_switch'))==3
m.calls=[]
for _ in range(10): tp(m)
assert not did(m,'reset_poweroptions_timer') and not did(m,'buzzeer_switch'); passed()
# At the cap for jump_ms a spin goes by letters, as Minimal's wheel does. Fast Navigation off: the covers
# flow on and each names the next letter's first album, its letter shown, jump_pace apart. Once in, a turn from
# fast_at keeps them, one each jump_ticks; slowing under fast_at gives albums back under the thumb, and a lift lands
# on the letter's first album. None of the held row, its entry or fold, nor the letters' slots or stage.
# With Fast Navigation on: the first carries the covers on to the next
# letter's first album, each after slides the row there through the albums between (slide_ms), its letter held (no
# LETTER_MS timer) and a click at the step; past the last letter, round to the first, and back from the first to the
# last, as the albums wrap.
# Once in, any turn keeps them, one each jump_ticks, back or slow; only a lift ends them: the row arrives, then folds
# back out, a frame each pass, then rests on the album named.
def first(seen): return all(FRUIT[i][0]!=FRUIT[i-1][0] for i in seen if i)
def plain(m): return not m.get(ps['th']+TH_AT['jump']) and not m.get(ps['th']+TH_AT['fold']) and (64-15)*160*160*4 not in m.live.values()
m=classic_light_new(DepthMachine,albums=9)  # Fast Navigation off
for r,name in zip(m.albums,FRUIT): m.word(r+O['REC_ALBUM'],m.string(name))
m.open(); m.handlers[sleep_hook+12]='stock_sleep'; m.fresh=1
tp(m); thold(m); tspin(m,300,-30); assert not letter_on(m)  # 318 ticks/s; at the cap, short of jump_ms
seen={tcaption(m)}; m.calls=[]
for _ in range(50): tspin(m,17,-30); seen.add(tcaption(m)); tpaint(m); assert plain(m)
assert letter_on(m) and len({c[0] for c in seen})>=4 and did(m,'buzzeer_switch')
seen={tcaption(m)}
for _ in range(40): tspin(m,17,-4); seen.add(tcaption(m))  # 42 ticks/s: a letter a beat, 9 passes or so
assert letter_on(m) and len({c[0] for c in seen})>=2 and plain(m)
tspin(m,100,-1); index=tindex(m); tspin(m,500,-1)  # 11 ticks/s
assert tindex(m)!=index or toff(m)!=0
trest(m); assert toff(m)==0 and tcaption(m)==FRUIT[tindex(m)] and plain(m); passed()
m=classic_light_new(DepthMachine,albums=9); m.config['BIGLIBRARY']='1'  # Fast Navigation
for r,name in zip(m.albums,FRUIT): m.word(r+O['REC_ALBUM'],m.string(name))
m.open(); m.handlers[sleep_hook+12]='stock_sleep'; m.fresh=1
m.word(m.slide+O['SLIDE_INDEX'],5)  # from Date: past big_jump_ms and the entry, round the nine to an early letter
tp(m); assert (15+1)*160*160*4 in m.live.values()  # opened on: no slot held for the half copies, made in a buffer of their own
thold(m); tspin(m,200,-30); assert not m.get(ps['th']+TH_AT['jump'])  # 318 ticks/s; at the cap, short of big_jump_ms
for _ in range(40):
    if m.get(ps['th']+TH_AT['jump']): break
    tspin(m,17,-30)
assert m.get(ps['th']+TH_AT['jump']) and tfloat(m,'enter')>0  # by letters, the entry first
seen=[ttarget(m)]; m.calls=[]; slid=0
for _ in range(60):  # the entry: enter_albums at the cap's 20 albums a second; then a letter a pass or so
    if seen[-1]==8: break
    tspin(m,17,-30); i=ttarget(m)
    if seen[-1]!=i: seen.append(i); slid|=toff(m)!=0  # on its way, part through an album
    n=len(m.draws); tpaint(m); assert len(m.draws)==n+1  # a frame mid-slide
assert not letter_on(m) and len(seen)>=4 and seen[1:]==sorted(seen[1:]) and seen[-1]==8 and first(seen[1:]) and slid
assert did(m,'buzzeer_switch'); tarrive(m); assert tindex(m)==8 and toff(m)==0 and tcaption(m)==FRUIT[8]
for back,to in ((-30,0),(30,8)):  # on past the last: the first letter's first album; back past it: the last's
    m.calls=[]
    for _ in range(10):
        if ttarget(m)==to: break
        tp(m,back)
    assert ttarget(m)==to and did(m,'buzzeer_switch') and not letter_on(m)
    tarrive(m); assert tindex(m)==to and toff(m)==0 and tcaption(m)==FRUIT[to]
seen=[tindex(m)]
for _ in range(30):  # 42 ticks/s back, under half the cap's: a letter back each 7 passes or so
    tspin(m,17,4); i=ttarget(m)
    if seen[-1]!=i: seen.append(i)
assert 4<=len(seen)<=6 and seen==sorted(seen,reverse=True) and first(seen)
tspin(m,100,-2); index=ttarget(m); tspin(m,500,-2)  # 21 ticks/s, under fast_at: letters still
assert ttarget(m)>index and first([ttarget(m)]) and not letter_on(m)
tarrive(m); assert tindex(m)==ttarget(m) and toff(m)==0 and tcaption(m)==FRUIT[tindex(m)]
for _ in range(O['LETTER_MS']//17+2): tp(m)  # the thumb resting, past LETTER_MS: the letter's still drawn
m.letters=[]; tpaint(m); assert [l['text'] for l in m.letters]==[FRUIT[tindex(m)][0]]
index=tindex(m); m.word(ps['wheel_held'],0); tp(m); tp(m); tp(m)  # past contact_ms
for _ in range(17):  # 289 ms of CF_FOLD_MS
    m.calls=[]; tp(m); assert ('widget_invalidate_force',m.slide) in [c[:2] for c in m.calls] and tindex(m)==index and toff(m)==0
trest(m); assert tindex(m)==index and toff(m)==0 and tcaption(m)==FRUIT[index]
m.letters=[]; tpaint(m); assert not m.letters; passed()
# Fast Navigation's letters last till the lift, so they start at a faster spin of their own: big_jump_at for big_jump_ms,
# where off keeps jump_at for jump_ms. 42 and 64 ticks/s, held past jump_ms, stay albums with it on and go by
# letters off; on, letters start big_jump_ms after the rate reaches big_jump_at.
for big in (1,0):
    for units in (-4,-6):
        m=fruit_page(big); rate=-units*36/200/.017  # ticks/s
        assert (cfs(m,'jump_at'),cfs(m,'jump_ms'),cfs(m,'big_jump_at'),cfs(m,'big_jump_ms'))==(32,700,75,240)
        assert cfs(m,'jump_at')<rate<cfs(m,'big_jump_at')
        thold(m); tspin(m,cfs(m,'jump_ms')+600,units)
        assert (not m.get(ps['th']+TH_AT['jump']) and not letter_on(m)) if big else letter_on(m)
        trest(m); passed()
m=fruit_page(1); thold(m); t=0; at=None
while not m.get(ps['th']+TH_AT['jump']) and t<2000:
    tp(m,-30); t+=17  # 318 ticks/s
    if at is None and tfloat(m,'rate')>=cfs(m,'big_jump_at'): at=t
assert at is not None and cfs(m,'big_jump_ms')-17<=t-at<=cfs(m,'big_jump_ms')+17; passed()
# The Year sort's years (CF_YEAR, 1<<31) are held as letters are: the digits in a box as tall as the letter's, as wide as
# they need with the letter's padding, centred; undated, an en dash in the letter's own square.
# Classic's letter is LETTER_PX; a theme with its own letter px (here Classic's set to 44) pads and sizes the year by it.
LPX=theme_offset('letter_px'); T=m.call(address=payload_syms['theme'],args=(0,0,0,0),gap=0)&0xffffffff
assert struct.unpack('<h',m.u.mem_read(T+LPX,2))[0]==O['LETTER_PX'] and m.get(T+theme_offset('letter_raw'))&0xff==1  # Classic's
m.char_px=30.0; LB=O['LETTER_BOX']; sw,sh=(signed(m.get(m.slide+O[k])) for k in ('W_W','W_H'))
for px in (O['LETTER_PX'],44):
    m.u.mem_write(T+LPX,struct.pack('<h',px))
    for key,text in ((1<<31|1994,'1994'),(1<<31,'\u2013')):
        m.call(address=ps['coverflow_letter_hold'],args=(m.slide,key,0,0),gap=0); m.letters=[]; m.rounded=[]; tpaint(m)
        assert [l['text'] for l in m.letters]==[text] and m.letters[0]['font'][1]==px,m.letters
        bw=max(LB,int(m.char_px*len(text))+LB-px); box=((sw-bw)//2,(sh-LB)//2,bw,LB)
        assert m.letters[0]['rect']==box and (bw>LB)==(len(text)==4),(px,m.letters)
        assert [r['rect'] for r in m.rounded if r['kind']=='fill' and r['color']==O['LETTER_ALPHA']<<24|O['FILL_RGB']]==[box]
m.u.mem_write(T+LPX,struct.pack('<h',O['LETTER_PX']))
m.call(address=ps['coverflow_letter'],args=(m.slide,0,0,0),gap=0); m.letters=[]; tpaint(m); assert not m.letters; passed()
# A page closed under its held letter (Return, the thumb still on the wheel) takes the letter with it: no lift is left
# to end it, and the next widget at the slide's address would wear it.
m.call(address=ps['coverflow_letter_hold'],args=(m.slide,ord('B'),0,0),gap=0); m.letters=[]; tpaint(m); assert [l['text'] for l in m.letters]==['B']
m.close(); m.letters=[]; tpaint(m); assert not m.letters; passed()
# chord_gate: Centre under a held Return is dropped whole while the wheel's raw, the covers not landed for it.
m=thumb_page(); tp(m); thold(m); tspin(m,300,-30); off=toff(m)
assert twake(m,O['EVT_KEY_DOWN'],O['KEY_RETURN']) and not twake(m,O['EVT_KEY_DOWN']) and toff(m)==off and m.top==m.page; passed()
# hold_wheel: ticks while the page slides in wait, raw off, and play in as a step; the turn going on takes over from
# that step, its goal kept. A tick the queue still held as the wheel went raw goes nowhere.
m=thumb_page(); m.animating=1; tp(m); assert traw(m)==0 and m.call(gap=100)==11 and m.call(gap=20)==11 and not m.slides and toff(m)==0
m.animating=0; m.advance(40); a=m.get(m.slide+O['SLIDE_ANIMATOR']); assert a and signed(m.get(a+O['ANIM_X_TO']))<0
tp(m,ms=1); assert traw(m)==2 and m.get(m.slide+O['SLIDE_ANIMATOR'])==a
held=signed(m.get(a+O['ANIM_X_TO'])); thold(m)
m.u.mem_write(m.slide+O['SLIDE_OFFSET'],struct.pack('<i',-20)); tp(m,-10)
assert m.get(m.slide+O['SLIDE_ANIMATOR'])==0 and did(m,'widget_animator_destroy') and -held//O['CF_STRIDE']>=0 and not m.slides
off=toff(m); assert m.call(gap=0)==11 and m.get(m.slide+O['SLIDE_ANIMATOR'])==0 and toff(m)==off
trest(m); assert toff(m)==0; passed()
# The arch's cost, in instructions: fully formed, within a mid-turn frame's ceiling. What a frame costs on the device is measured
# with the --dev gaps; this keeps a change from quietly doubling it.
m=thumb_page(); n=[0]; h=m.u.hook_add(UC_HOOK_BLOCK,lambda u,a,size,x: n.__setitem__(0,n[0]+size//4),begin=BASE,end=SCRATCH-1)
tp(m); tpaint(m); assert m.draws; m.word(m.slide+O['SLIDE_OFFSET'],-O['CF_STRIDE']//4); n[0]=0
m.word(m.slide+O['SLIDE_ANIMATOR'],1)  # a step's frame, the covers moving (no animator is ever called by a paint)
tpaint(m); turn_cost=n[0]; m.word(m.slide+O['SLIDE_ANIMATOR'],0); m.word(m.slide+O['SLIDE_OFFSET'],0); thold(m); no_letters(m); tspin(m,600,-110); assert struct.unpack('<f',m.u.mem_read(ps['th']+156,4))[0]>.9  # th.arch: formed (Fast Navigation off)
n[0]=0; draws=len(m.draws); tpaint(m); row_cost=n[0]; m.u.hook_del(h)
assert len(m.draws)==draws+1 and 1_000_000<turn_cost<5_000_000 and row_cost<5_700_000,(turn_cost,row_cost); passed()
cost_line('coverflow arch turn frame',turn_cost); cost_line('coverflow arch row frame',row_cost)
# Compare the MIPS and host frames byte for byte for both leans in Minimal and Classic.
# The four ceilings cover the moving shelf, held row, fold and entry. Allow for compiler
# differences while catching a return to checking both edges for every body pixel.
wide=[cover_pixels(200+j) for j in range(15)]; ALL=(1<<15)-1
FRAME_BOUND={0:4_300_000,1:3_750_000,2:3_500_000,3:3_800_000}
for name,style in (('Minimal',{k:v for k,v in theme_builtins()[0].items() if k.startswith('cf.')}),('Classic',{**cl_style,'cf.radius':0})):
    cases=[(0,ALL),(16384,ALL)]+[c for lean in (1,-1) for c in ((0,ALL,1,lean,-3200*lean),(20000*lean,ALL,1,lean,-3200*lean),(0,ALL,2,lean,CF_DEFINES['CF_FOLD_MS']//2,-3200*lean),
                                                              (-8192*lean,ALL,3,lean,-2500*lean,style['cf.enter_albums']*500),
                                                              (-8192*lean,ALL,3,lean,-2500*lean,style['cf.enter_albums']*150))]
    want=host_render(wide,cases,style)
    m=built_with(DepthMachine,dict(THEME='0' if name=='Minimal' else '1',LIGHT='0'))
    tex=m.big_alloc(15*160*160*4); m.u.mem_write(tex,b''.join(wide)); ring=m.big_alloc(60); frame=m.big_alloc(4*O['CF_VIEW_W']*style['cf.view_h'])
    for k in range(15): m.word(ring+4*k,tex+k*160*160*4)
    n=[0]; h=m.u.hook_add(UC_HOOK_BLOCK,lambda u,a,size,x: n.__setitem__(0,n[0]+size//4),begin=BASE,end=SCRATCH-1)
    for c,host in zip(cases,want):
        th_set(m,*c[2:]); n[0]=0
        m.call(address=ps['coverflow_render'],args=(frame,O['CF_VIEW_W'],c[0],ring+16),gap=0,count=50_000_000)
        assert bytes(m.u.mem_read(frame,len(host)))==host,(name,c)
        assert n[0]<FRAME_BOUND.get(c[2] if len(c)>2 else 0,1<<30),(name,c,n[0])
        cost_line(f'coverflow render {name} {cases.index(c)}',n[0])
    m.u.hook_del(h); th_set(m); passed()
# Going by letters, as MIPS, the held row from half copies: each album's <key>.jpg.half read whole (80 x 80 texels, raw)
# by the loader (its thread's body run at each wake-up, as the emulator runs no threads), LD_SLOTS a paint, nearest the
# middle of the window of the letter gone to first, spread two by two into its texture, mid-slide the frame byte for byte
# the host's from the same copies and the same held row (its window's middle, round the nine albums, one of the nine); one
# cut short is none, its own art decoding instead.
# The release build carries no dev-only code (the gap log's).
assert ('gaps' in payload_syms)==bool(manifest['dev'])  # the gap log
PAINT_BOUND=3_500_000
for cut in (False,True):
    m=classic_light_new(HalfMachine,albums=9); m.cut=cut; m.config['BIGLIBRARY']='1'
    n=[0]; h=m.u.hook_add(UC_HOOK_BLOCK,lambda u,a,size,x: n.__setitem__(0,n[0]+size//4),begin=BASE,end=SCRATCH-1)  # before any code runs
    for r,name in zip(m.albums,FRUIT): m.word(r+O['REC_ALBUM'],m.string(name))
    m.open(); m.handlers[sleep_hook+12]='stock_sleep'; m.fresh=1
    tp(m); thold(m); tspin(m,200,-30)
    for _ in range(80):  # into letters (enter_albums at the cap's speed), the row on its way to the letter
        if m.get(ps['th']+TH_AT['jump']) and tfloat(m,'enter')<=0 and tfloat(m,'pos')!=tfloat(m,'goal'): break
        tspin(m,17,-30)
    pos=tfloat(m,'pos'); assert tfloat(m,'goal')!=pos and tfloat(m,'enter')<=0
    m.opened=[]; m.loads=[]; tpaint(m); assert len(m.opened)==min(CF_DEFINES['LD_SLOTS'],9) and m.wakes==1
    LETTERS_HEAP=((64-15)*160*160*4,CF_DEFINES['LD_SLOTS']*80*80*4)  # FX_POOL's slots past the shelf's, the loader's stage
    assert all(b in m.live.values() for b in LETTERS_HEAP)
    tpaint(m)
    if cut:  # each copy cut short: every album's own art, decoded
        assert len(m.opened)==9 and len(m.loads)==9; passed(); continue
    assert len(m.opened)==9 and not m.loads  # nine albums round the ring, all from their copies, no decode
    q=math.floor(pos+.5); frac=int(struct.unpack('<f',struct.pack('<f',pos-q))[0]*65536); c=(tindex(m)+q)%9
    lean=signed(m.get(ps['th']+TH_AT['lean']))
    held=(*(tfloat(m,f) for f in ('hold_lead','hold_run','hold_xrun','hold_xs')),signed(m.get(ps['th']+TH_AT['hold_k'])))
    case=(frac,ALL,4,lean,0,0,*held); style={**cl_style,'cf.radius':0}
    sh,sh0=host_render([cover_pixels(0)]*15,[case,(0,*case[1:])],style,windows=True)[1]  # the window's middle, the host's from the same held row, and at its letter
    g=(tindex(m)+math.floor(tfloat(m,'goal')+.5)+sh0)%9  # the middle of the window of the letter gone to
    near=[0]+[o for d in range(1,5) for o in (d,-d)]  # fx_window's order: nearest that window's middle first
    tex={(g+o)%9:spread(m.files[p]) for o,p in zip(near,m.opened)}
    host=host_render([tex[(c+sh+k-7)%9] for k in range(15)],[case],style,paper=0xffffff)[0]  # Light
    assert m.draws[-1][5]==host,(frac,lean,sh)
    # One whole paint going by letters, a pass on, the row still sliding (its window found twice, the loads all made, the
    # render over Light's paper, the big letter): under PAINT_BOUND, set over the 3.1 million it measured (3.6 with every pixel blended with the paper), the
    # last pass putting the paper under every pixel, opaque.
    tp(m); assert tfloat(m,'pos')!=tfloat(m,'goal'); draws=len(m.draws); n[0]=0
    tpaint(m); m.u.hook_del(h); assert len(m.draws)==draws+1 and n[0]<PAINT_BOUND,n[0]
    cost_line(f'coverflow letters paint cut={int(cut)}',n[0])
    trest(m); tpaint(m); assert LETTERS_HEAP[0] not in m.live.values() and LETTERS_HEAP[1] in m.live.values()  # landed: the slots freed, the stage kept
    m.close(); assert not any(b in m.live.values() for b in LETTERS_HEAP); passed()  # the page closed: the stage too

# A thread lowers itself (thread_lower(idle)): nice 19 through setpriority (o32 4097) on its own tid (gettid, 4222), and its
# reads, with idle (the loader, its first call), in the idle I/O class (ioprio_set, 4314, IOPRIO_WHO_PROCESS), best
# effort's lowest level when the kernel refuses idle; without (playlist art's worker, which holds stock's art locks) in
# best effort's lowest level alone. It returns what took (1: nice 19, plus the class << 1). Playlist art's worker does so
# first, once, so its reads and the ffmpeg runs it forks (which inherit both) stay below the player and the UI.
lower=payload_syms['thread_lower']
for address,idle,refused in ((lower,1,False),(lower,1,True),(lower,0,False),(lower,0,True),(payload_syms['pl_worker'],0,False)):
    m=Machine(); sc=[]
    def syscall(u,intno,unused,sc=sc,refused=refused,idle=idle):
        n,a,b,c=(u.reg_read(r) for r in (UC_MIPS_REG_V0,*REGS[:3])); sc.append((n,a,b,c)); bad=n==4314 and refused and (c==3<<13 or not idle)
        u.reg_write(UC_MIPS_REG_A3,int(bad)); u.reg_write(UC_MIPS_REG_V0,1 if bad else 321 if n==4222 else 0)
    m.u.hook_add(UC_HOOK_INTR,syscall)
    took=m.call(address=address,args=(idle,0,0,0),gap=0)
    tries=[(4314,1,321,3<<13)]*idle+[(4314,1,321,2<<13|7)]*(not idle or refused)
    assert [x[0] for x in sc[:1]]==[4222] and sc[1:2+len(tries)]==[(4097,0,321,19)]+tries,sc
    if address==lower: assert took==1|(0 if refused and not idle else 2 if refused or not idle else 3)<<1,took
    passed()

# Playlist art's SQLite stays off the UI thread: a rebuild's refresh only asks the worker (a thread, no sqlite3_open or
# _exec here), and an ask before its first read lands answers none and opens nothing. USB Storage joins that worker
# before stock's page takes the card, and none starts again while its page is there. Stock's lazy open of its shared connection (0x5ccb00) calls stock_db_open from
# 0x5ccb34, which sets the busy timeout on the connection it opened, so stock's writers wait out the worker's read.
m=PlArtMachine(); url=m.alloc(600)
m.call(address=payload_syms['playlist_art_refresh'],args=(0,0,0,0),gap=0)
assert m.call(address=payload_syms['playlist_art'],args=(3,m.string('Mix'),1,url),stack=(600,),gap=0)==0
assert not m.sql and m.threads==1 and m.get(payload_syms['pl']+20)==1; passed()
m.mock('system@GLIBC_2.0'); m.call(address=HOOKS['usbmode_page_init'][0],args=(0,0,0,0),gap=0)
assert m.order==[('join',0x77),('stock',0)],m.order
m.usb=1; m.call(address=payload_syms['playlist_art_refresh'],args=(0,0,0,0),gap=0)
assert m.call(address=payload_syms['playlist_art'],args=(3,m.string('Mix'),1,url),stack=(600,),gap=0)==0
assert m.threads==1 and m.get(payload_syms['pl']+20)==0; passed()
assert STOCK_DB_OPEN[0]==0x5ccb34
assert struct.unpack_from('<I',demo,fileoff(demo,0x5ccb34))[0]==jal(payload_syms['stock_db_open'])
m=PlArtMachine(); m.u.reg_write(UC_MIPS_REG_GP,0xa40120)
assert m.call(address=0x5ccb00,args=(m.string('/mnt/data/database.db'),0,0,0),gap=0)==1
# stock's own pragma on the connection it has just opened, after the hook's
assert m.sql==[('open','/mnt/data/database.db'),('exec',0xdb,'PRAGMA busy_timeout=500'),('exec',0xdb,'PRAGMA auto_vacuum=INCREMENTAL;')],m.sql; passed()

# Centre opens the album the caption names, at once, however far ahead of the covers that is (letters off).
m=thumb_page(); tp(m); thold(m); no_letters(m); tspin(m,600,-110); shown=tcaption(m); assert toff(m)!=0
assert m.confirm()==11 and toff(m)==0 and tcaption(m)==shown
index=tindex(m); assert m.dispatched()[-1][1]==m.nodes[m.slide]['children'][index] and shown==f'Album {index}'; passed()

# Cover Flow's tracks under Classic: the panel at 40,35 over the covers; header 57 rows, title 31 px bold, artist 18 px regular, alpha c0; the theme's rows at 25 px with a known length right at 20, an unknown's title full width: AWTK's px are the face's whole height, not its em.
PANEL_ROW=theme_builtins()[1]['page_row']; PANEL_SHOWN=(285-57)//PANEL_ROW; assert PANEL_SHOWN==7
for light,white in (('0',0xffffff),('1',0)):
    CONFIG['LIGHT']=light; m=classic_light_new(FlipMachine); del CONFIG['LIGHT']; m.open(); m.found=[m.song(f'T{i}') for i in range(9)]; [m.word(r+O['REC_CUE_END'],225) for r in m.found[:8]]; m.tracks(0); m.advance(300)
    panel=m.panel(); kids=m.nodes[panel]['children']; sheet=kids[0]; lv=m.find('list_view',panel); view=m.find('scroll_view',panel); rows=m.nodes[view]['children']
    title,artist=[w for w in kids if m.nodes[w]['type']=='hscroll_label']
    assert wbox(m,panel)==(40,9,294,285) and m.nodes[panel]['visible'] and wbox(m,sheet)==(0,0,294,285)
    assert m.get(panel+O['W_PARENT'])==m.page and m.nodes[m.page]['children'].index(panel)>m.nodes[m.page]['children'].index(m.covers())
    assert wbox(m,title)==(12,1,270,33) and wbox(m,artist)==(12,30,270,20) and m.face(title)==('classic-light',31) and m.face(artist)==('default',18)
    assert m.nodes[title]['text']=='Album 0' and m.nodes[artist]['text']=='Artist'
    assert m.nodes[title]['style:normal:text_color']&0xffffffff==0xff000000|white and m.nodes[artist]['style:normal:text_color']&0xffffffff==0xc0000000|white
    assert m.boxes==[(0,57,294,228),(0,0,294,228)] and m.nodes[view]['yslidable']==1 and m.nodes[view]['virtual_h']==9*PANEL_ROW
    assert [wbox(m,r) for r in rows]==[(0,i*PANEL_ROW,294,PANEL_ROW) for i in range(9)] and kids.index(lv)<kids.index(title)
    t,dur=m.row_labels(0); gt,gd=wbox(m,t),wbox(m,dur)
    assert gt[:2]==(12,0) and gt[0]+gt[2]<gd[0] and gd[0]+gd[2]==282 and gt[3]==gd[3]==PANEL_ROW and m.face(t)==('classic-light',25) and m.face(dur)==('default',20)
    assert m.nodes[dur]['style:normal:text_align_h']=='right' and m.nodes[dur]['style:normal:text_color']&0xffffffff==0xffaaaaaa and m.nodes[t]['text']=='T0'
    for w,px in ((title,31),(artist,18),(t,25),(dur,20)): assert wbox(m,w)[3]>=px  # boxes hold their fonts
    t8,=m.row_labels(8); g8=wbox(m,t8); assert g8[:2]==(12,0) and g8[0]+g8[2]==282  # T8's length unknown: no time, the title to 282
    # No text crosses the glass: the last whole row's stays clear, and what shows of the row under it ends before its caps start, 6 px into a 25 px face's box.
    assert 40+12>=corner_inset(26+9+57+(PANEL_SHOWN-1)*PANEL_ROW+(PANEL_ROW+25)//2) and 285-57-PANEL_SHOWN*PANEL_ROW<(PANEL_ROW-25)//2+6
    assert m.nodes[m.slide]['visible']==0 and m.nodes[[w for w in m.nodes[m.covers()]['children'] if m.nodes[w]['type']=='hscroll_label'][0]]['visible']==0 and m.nodes[m.covers()]['sensitive']==0 and m.nodes[m.covers()]['visible']
    assert not [w for w in m.nodes if m.nodes[w].get('name')==O.get('PAGE_TITLE')]; passed()  # no caption row: the bar's title is the page's name
# Multilingual album header and track rows must retain the same bold intent as Latin rows.
m=classic_light_new(FlipMachine)
m.word(m.albums[0]+O['REC_ALBUM'],m.string('テレサ・テン 中国語ベスト'))
m.word(m.albums[0]+O['REC_ARTIST'],m.string('テレサ・テン'))
m.open(); m.found=[m.song('小城故事'),m.song('Your Song')]
for record in m.found: m.word(record+O['REC_CUE_END'],225)
m.tracks(0); m.advance(300)
panel=m.panel(); head,artist=m.nodes[panel]['children'][2:4]
by_name={m.nodes[m.row_labels(i)[0]]['text']:m.row_labels(i) for i in range(2)}
assert set(by_name)=={'小城故事','Your Song'},by_name
row0,time0=by_name['小城故事']; row1,time1=by_name['Your Song']
assert m.nodes[head].get('_q2_bold_fallback')==1
assert not m.nodes[artist].get('_q2_bold_fallback',0)
assert m.nodes[row0].get('_q2_bold_fallback')==1 and not m.nodes[row1].get('_q2_bold_fallback',0)
assert not m.nodes[time0].get('_q2_bold_fallback',0) and not m.nodes[time1].get('_q2_bold_fallback',0)
passed()

# Its painters: the sheet the paper and the header's fill at f0, darker on top; over the rows the soft shadow, and the border outside, flat, the same on every side.
m=flip_open(); m.advance(300); panel=m.panel(); sheet=m.nodes[panel]['children'][0]
m.bands=[]; m.call(address=HOOKS['widget_on_paint_border'][0],args=(sheet,m.canvas,0,0),gap=0,clear=False); sheet_bands=m.bands[:]
fill=[b for b in m.bands if b[3]==1]; assert m.bands[0][:4]==(0,0,294,285) and len(fill)==57 and [b[1] for b in fill]==list(range(57)) and all(b[0]==0 and b[2]==294 and b[4]>>24==0xf0 for b in fill)
assert fill[0][4]&0xffffff==0xb28d6d and fill[-1][4]&0xffffff==0xd0ac8b
m.bands=[]; m.call(address=HOOKS['widget_on_paint_border'][0],args=(panel,m.canvas,0,0),gap=0,clear=False)
shade=[(b[1],b[4]>>24) for b in m.bands if b[2]==294 and b[3]==1]
assert shade==[(55+j,a) for j,a in enumerate((0,28,54,50,41,27,14,0))] or shade==[(55+j,a) for j,a in enumerate((0,28,54,50,41,27,14,0)) if a]
panel_frame(sheet_bands+m.bands,0,0,294,285,'1')
CONFIG['LIGHT']='0'; m=flip_open(); del CONFIG['LIGHT']; m.advance(300); panel=m.panel(); m.bands=[]
for w in (m.nodes[panel]['children'][0],panel): m.call(address=HOOKS['widget_on_paint_border'][0],args=(w,m.canvas,0,0),gap=0,clear=False)
assert m.bands[0][4]==0xff000000; panel_frame(m.bands,0,0,294,285,'0'); passed()
# A short album: the list only as tall as its rows, the paper below. 8 tracks: 7 show, the list scrolls under the header, which stays.
m=classic_light_new(FlipMachine); m.open(); m.found=[m.song('T')]; m.tracks(0); m.advance(300)
assert m.boxes==[(0,57,294,PANEL_ROW),(0,0,294,PANEL_ROW)]; passed()
# Decode and query first: nothing turns until the panel is captured, by stock's offline canvas, as the screen's format, at the panel's screen place.
m=flip_open(); names=[c[0] for c in m.calls]
for a,b in (('getMusicByAlbum','canvas_offline_create'),('canvas_offline_create','canvas_offline_begin_draw'),('canvas_offline_begin_draw','canvas_translate'),('canvas_translate','widget_paint'),('widget_paint','canvas_offline_end_draw'),('canvas_offline_end_draw','canvas_offline_destroy')):
    assert names.index(a)<names.index(b),(a,b)
c=[c for c in m.calls if c[0]=='canvas_offline_create'][0]; assert c[1:4]==(375,320,3)
assert [c[2:4] for c in m.calls if c[0]=='canvas_translate']==[(signed(m.get(m.page+O['W_X'])),signed(m.get(m.page+O['W_Y'])))]
assert [c[1] for c in m.calls if c[0]=='widget_paint']==[m.panel()] and not m.nodes[m.panel()]['visible'] and not m.draws[1:]; passed()
# No canvas: no text on the back, the paper instead; the panel still comes.
n=classic_light_new(NoCanvas); n.open(); flip_click(n); n.now+=270; last=n.frame(); assert px_at(last,187,150) in (0xff000000,0xffffffff); n.advance(20); assert n.nodes[n.panel()]['visible']; passed()
# The turn: no timer of its own past 270 ms; the first frame the cover with no reflection, its sides as the shelf drew them;
# 56 ms in, the ease-out's half way, the cover is nearly edge on: the back's sliver on the axis, the paper beside it; at the end the panel's capture, in the screen's byte order as the frame, parted 24.
m=flip_open(); covers=m.covers(); assert not m.nodes[m.panel()]['visible']
f0=m.frame(); m.advance(56); f1=m.frame(); m.now+=214; f2=m.frame(); m.advance(5); assert m.nodes[m.panel()]['visible']
assert px_at(f2,187,150)==px_at(f2,40,9)==px_at(f2,333,293)==0xff203040  # the panel's as captured, opaque: the frame is the screen's BGRA8888
assert px_at(f0,187,150)!=0xffffffff and px_at(f0,187,32+162)==0xffffffff  # the cover, nothing under it
assert px_at(f1,187,100)==px_at(f1,186,100)==px_at(f1,187,200)==0xff203040 and px_at(f1,185,100)==px_at(f1,188,100)==px_at(f1,185,200)==px_at(f1,188,200)==0xffffffff  # almost edge on: a 2 px sliver of the back on the axis, the paper beside it
assert f0!=f1!=f2; passed()
# The wheel, Centre and Return wait during the turn; a second Centre or Return does nothing; a held tick lands after it.
m=flip_open(); n0=len(m.lcds)
assert m.key()==11 and len(m.lcds)==n0 and m.nodes[m.panel()]['visible']==0
assert m.call(O['KEY_CENTER'],gap=2000)==11 and not [c for c in m.calls if c[0] in ('on_home_music_onclick','screen_action')]
assert m.call(gap=0)==11
m.advance(300); view=m.find('scroll_view'); m.paint(view); assert m.selected(view)==1 and len(m.lcds)==n0; passed()
# Return: the panel captured again as it stands, hidden, the same path back eased out, then the covers again and every buffer freed.
m=classic_light_new(FlipMachine); m.open(); held=flip_held(m); flip_click(m); assert len(flip_backs(m))==1; forward=[]
for t in (0,45,45,45,45,45): m.advance(t); forward.append(m.frame())
m.advance(60); destroyed=len(m.destroyed); assert m.key()==11; assert m.lcds[1:] and not m.nodes[m.panel()]['visible']
assert m.key()==11  # a second Return is nothing
back=[]
for t in (45,45,45,45,45): m.advance(t); back.append(m.frame())
assert px_at(back[0],187,150)==0xff203040 and px_at(back[1],187,150)!=0xff203040 and len({bytes(f) for f in back})==5,'back eased out: past edge on within 90 ms'
assert px_at(back[-1],187,150)==px_at(forward[0],187,150),'back at the cover'
m.advance(50)
assert not m.panel() and m.nodes[m.slide]['visible'] and m.nodes[m.covers()]['sensitive']==1 and all(m.nodes[w]['visible'] for w in m.nodes[m.covers()]['children'])
assert len(m.destroyed)==destroyed+1 and flip_held(m)==held and not [t for t in m.timers.values() if t[1] in (payload_syms['flip_tick'],)]
m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.slide,m.canvas,0,0),gap=0,clear=False,count=50_000_000); assert m.draws[-1][3][3]==242 and m.key()==11 and m.homes==1; passed()
# At rest the turn's buffers are gone: the shelf's frame, parted, drawn as the turn's last frame showed it outside the panel;
# Return takes them again for the way back, which still draws, and frees them at its end.
for light in ('0','1'):
    CONFIG['LIGHT']=light; m=classic_light_new(FlipMachine); del CONFIG['LIGHT']; m.open(); held=flip_held(m); flip_click(m); m.now+=270; last=m.frame(); m.advance(20)
    assert m.nodes[m.panel()]['visible'] and flip_held(m)==held and not flip_backs(m),light
    rest=rest_view(m); assert len(m.draws)==2 and all(rest[y][x]==px_at(last,x,y) for y in range(294) for x in range(375) if not (40<=x<335 and y>=9)),light
    assert m.key()==11 and len(flip_backs(m))==1; m.advance(135); assert m.frame()!=last; m.advance(200)
    assert not m.panel() and flip_held(m)==held and m.nodes[m.slide]['visible'],light; passed()
# The page closing mid-turn frees them, and leaves nothing timed.
m=classic_light_new(FlipMachine); m.open(); flip_click(m); made=list(m.frames); assert len(flip_backs(m))==1
m.close(); assert sorted(m.destroyed)==sorted(made) and not flip_backs(m) and not [t for t in m.timers.values() if t[1]==payload_syms['flip_tick']]; passed()
# Centre in the gap before Return's flip_close, or a stray timer: the live frame and back are kept, one panel, no text list; the next Return goes back and frees them.
for armed,gap in ((1,0),(0,0),(0,100)):
    m=classic_light_new(FlipMachine); m.open(); held=flip_held(m); flip_click(m); m.advance(gap or 300); panel=m.panel(); live=flip_backs(m),list(m.frames); lcds=len(m.lcds); kids=m.nodes[panel]['children']
    if armed: assert m.key(run=False)==11
    flip_click(m)
    assert (flip_backs(m),list(m.frames))==live and len(m.lcds)==lcds and m.panel()==panel and m.nodes[panel]['children']==kids and len([w for w in m.nodes[m.page]['children'] if wbox(m,w)[2]==294])==1 and not m.nodes[m.slide]['visible'] and m.nodes[m.covers()]['visible']
    m.advance(300); assert m.nodes[panel]['visible']; assert m.key()==11; m.advance(0); m.advance(300)
    assert not m.panel() and flip_held(m)==held and m.nodes[m.slide]['visible']; passed()
# Centre plays the row, Return as today; a missing card says so in the header.
m=flip_open(); m.advance(300); view=m.find('scroll_view'); r=m.nodes[view]['children'][1]; f,ctx=m.handler(r,O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert not m.plays; m.advance(1)  # Classic's landing: the row lit, it plays at the next loop (cf.land_press 0)
assert m.plays[-1][0]=='playing_page' and m.plays[-1][2]==1 and m.plays[-1][3]==0xff10 and m.play_names==['T1','T2'] and m.nodes[m.panel()]['visible']; passed()
# The landing: the press opens Now Playing (here a window with Classic's leaning art), and until its motion ends Centre, through
# ringnav, does nothing; a turn of the wheel or Return ends it and goes on, the song played at once if the press has not run.
# A Return before Now Playing is the key target (its open event) only ends it: Cover Flow's page under it would take it.
m=land_click(); assert m.call(O['KEY_CENTER'],gap=0)==11 and m.top==m.page and not m.plays and m.nodes[m.panel()]['visible']
m.advance(1); assert m.plays and m.top==m.np; land_paint(m)
assert m.nodes[m.np]['open_anim_hint']==m.nodes[m.np]['close_anim_hint']==''  # only the cover flies, both ways
assert m.call(O['KEY_CENTER'],gap=0)==11 and m.top==m.np and landing(m)==1
m.advance(608); assert m.top==m.np and len(m.plays)==1 and landing(m)==1; passed()  # held over the art
# What a tick of the motion costs, in instructions, up to the one that lands it (slant_render's): 11.5 M with every pixel blended.
m=land_click(); m.advance(1); n=[0]; ticks=[]  # counted from before the first frame: Unicorn hooks no block it has run
h=m.u.hook_add(UC_HOOK_BLOCK,lambda u,a,size,x: n.__setitem__(0,n[0]+size//4),begin=BASE,end=SCRATCH-1); land_paint(m)
for _ in range(36): n[0]=0; m.advance(16); ticks.append(n[0])
m.u.hook_del(h); assert landing(m)==1 and 1_000_000<max(ticks)<3_700_000,ticks
cost_line('coverflow landing tick',max(ticks)); passed()
# Now Playing closing: the cover flies back onto the shelf, the panel shut; with Reduce Motion on, nothing flies and the shelf is there.
def still_flight():
    for still in (0,1):
        m=land_click(); m.advance(1); land_paint(m); m.advance(3000); assert not landing(m)
        m.nodes.setdefault(m.wm,{'type':'window_manager','handlers':[]})['children']=[m.page,m.np]; m.word(syms['mcl_pdeqplaylist'],m.deque([m.albums[0]])); m.word(O['MCL_POS'],0)
        m.call(address=payload_syms['pod_value'],args=(POD['POD_REDUCE_MOTION'],0,0,0),gap=0); m.word(ps['reduce_motion'],still)
        f,ctx=m.handler(m.np,O['EVT_WINDOW_CLOSE']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
        flying=[t for t in m.timers.values() if t[1]==payload_syms['back_tick']]
        assert len(flying)==(not still) and not m.panel() and m.nodes[m.slide].get('visible',1),still
still_flight(); passed()
# Centred, full screen and under the status bar: the first paint is the window's whole frame; the landed cover is drawn from
# the art's own paint; and closing, the cover flies back, over the bar too from full screen, each frame within the page's budget.
def paint_of(m,w): m.draws=[]; m.bands=[]; m.call(address=payload_syms['coverflow_paint'],args=(w,m.canvas,0,0),gap=0,clear=False,count=50_000_000); return m.draws
def centred_flight(full):
    m=land_click(full)
    side=O['NP_CENT_ART'] if full else 187; h=320 if full else 294; m.advance(1); assert m.top==m.np and landing(m)==1
    d=paint_of(m,m.np); assert [x[3] for x in d]==[(0,0,375,h)] and d[0][4]&1
    m.advance(608); assert landing(m)==1 and not paint_of(m,m.np)
    d=paint_of(m,m.np_art); assert [x[3] for x in d]==[(0,0,side,side)] and not d[0][4]&1; m.advance(3000); assert not landing(m)
    m.nodes.setdefault(m.wm,{'type':'window_manager','handlers':[]})['children']=[m.page,m.np]; m.word(syms['mcl_pdeqplaylist'],m.deque([m.albums[0]])); m.word(O['MCL_POS'],0)
    held=set(m.frames)-set(m.destroyed); f,ctx=m.handler(m.np,O['EVT_WINDOW_CLOSE']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert [t for t in m.timers.values() if t[1]==payload_syms['back_tick']] and not m.panel()
    m.stack.remove(m.np); m.top=m.page; over=[]
    for _ in range(4): over.append([x[3] for x in paint_of(m,m.bar)]); assert len(paint_of(m,m.slide))==1; m.advance(208)
    assert over[0]==([(0,0,375,26)] if full else []) and not over[-1],over
    m.advance(200); assert not [t for t in m.timers.values() if t[1]==payload_syms['back_tick']] and set(m.frames)-set(m.destroyed)<=held
    assert not paint_of(m,m.bar) and not m.bands and len(paint_of(m,m.slide))==1
for full in (1,0): centred_flight(full); passed()
# A 320px player cover, as player_parsecover_thd asks for it. Fine lines in the last moving
# frame must match Now Playing's own bitmap scaler, including the phase of each row and column.
def centred_detail(full):
    m=land_click(full); m.art_sizes={'coverpic.jpg':(320,320)}
    m.byte(syms['g_playcover_type'],1 if full else 0); m.advance(1)
    first=paint_of(m,m.np)
    if not full:  # the song starts while the player is still reading its cover
        m.advance(800)
        assert len(m.plays)==1 and flip_backs(m) and paint_of(m,m.np)==first
        m.byte(syms['g_playcover_type'],1); m.byte(syms['g_backlight_status'],1)
        m.call(address=payload_syms['np_art_poll'],args=(0,0,0,0),gap=0)
        m.advance(16)
    m.advance(592)
    frame=paint_of(m,m.np)[0][1]; x,y,n,_=wbox(m,m.np_art)
    def bitmap(side,px,fmt):
        b=m.alloc(0x48); m.u.mem_write(b,struct.pack('<3IHHII',side,side,side*4,0,fmt,0,px))
        rect=m.alloc(16); m.u.mem_write(rect,struct.pack('<4f',0,0,side,side))
        return b,rect
    src,sr=bitmap(320,m.pixels['file:///tmp/coverpic.jpg'],1)
    out=m.big_alloc(n*n*4); dst,dr=bitmap(n,out,3)
    assert m.call(address=payload_syms['ringnav_blend'],args=(dst,src,dr,sr),stack=(255,),gap=0)==0
    for j in range(8,n-8):  # outside the rounded corners
        row=m.get(frame+0x14)+(y+j)*m.get(frame+8)+4*x
        assert m.u.mem_read(row,n*4)==m.u.mem_read(out+j*n*4,n*4),(n,j)
    m.advance(16); assert not landing(m)
for full in (1,0): centred_detail(full); passed()
for waiting in (0,1):
    for k in (O['KEY_NEXT'],O['KEY_RETURN']):
        m=land_click()
        if waiting: m.byte(syms['g_playcover_type'],0)
        m.advance(1); land_paint(m); m.word(m.wm+O['W_KEY_TARGET'],m.np); m.advance(800 if waiting else 100)
        assert landing(m) and flip_backs(m)
        assert m.call(k,gap=0)!=11 and not landing(m) and len(m.plays)==1; passed()  # cut short, the key on to Now Playing
for k,stop in ((O['KEY_NEXT'],0),(O['KEY_RETURN'],1)):
    m=land_click(); m.word(m.wm+O['W_KEY_TARGET'],m.page); ret=m.call(k,gap=0)  # Cover Flow's page has the keys
    assert (ret==11)==stop, ret
    assert m.plays and not landing(m) and m.top==m.np
    m.advance(400); assert len(m.plays)==1; passed()  # the press: plays now, the early Return kept from Cover Flow's page
# Cover Flow's page keeps the keys until a page opened over it has its open event (Now Playing from a pick, a landing's second
# Return): its keyup drops a Return then, not turning the panel back unseen. Under a dialog (a toast) the Return is its own.
for kind,name,turns in (('window','playing_page',0),('dialog','msginfo_dialog',1)):
    m=flip_open(); m.advance(300); m.top=m.node(kind,name); m.stack.append(m.top)
    f,ctx=m.handler(m.page,O['EVT_KEY_UP']); ev=m.alloc(0x40); m.word(ev,O['EVT_KEY_UP']); m.word(ev+O['EVENT_KEY'],O['KEY_RETURN'])
    assert m.call(address=f,args=(ctx,ev,0,0),gap=0)==11
    assert len([t for t in m.timers.values() if t[1]==payload_syms['flip_close']])==turns,kind; passed()
m=flip_open(); m.advance(300); m.missing=True; r=m.nodes[m.find('scroll_view')]['children'][0]; f,ctx=m.handler(r,O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
assert not m.plays and m.nodes[[w for w in m.nodes[m.panel()]['children'] if m.nodes[w]['type']=='hscroll_label'][0]]['text']=='Storage unavailable'; passed()
# The list scrolls by the wheel inside the panel, the header its sibling, so it stays; Go to Album's tracks alone have no covers to turn.
m=classic_light_new(FlipMachine); m.open(); m.found=[m.song(f'T{i}') for i in range(9)]; [m.word(r+O['REC_CUE_END'],225) for r in m.found]; m.tracks(0); m.advance(300); view=m.find('scroll_view')
for _ in range(8): m.call()
head=[w for w in m.nodes[m.panel()]['children'] if m.nodes[w]['type']=='hscroll_label']; assert m.selected(view)==8 and all(m.get(w+O['W_PARENT'])==m.panel() for w in head) and view not in m.nodes[m.panel()]['children']; passed()
m=classic_light_new(FlipMachine); m.open(); assert m.call(address=payload_syms['coverflow_goto_album'],args=(m.albums[0],0,0,0),gap=0)==1; m.page=m.top; assert not m.panel() and not [c for c in m.calls if c[0]=='canvas_offline_create'] and m.nodes[m.find('scroll_view')]['children'] and wbox(m,m.nodes[m.find('scroll_view')]['children'][0])[2]==375; passed()
# The selection on a row: the band across the list's 294, its labels white over it.
m=flip_open(); m.advance(300); view=m.find('scroll_view'); m.word(view+O['W_W'],294); m.call(); m.paint(view); assert m.selected(view)==1 and m.sel()[0]==0 and m.sel()[2]==294 and m.sel()[3]==PANEL_ROW; passed()
# ... a CJK title in the system font, a Cyrillic one in bold, both at the fallback's px: each box holds its font.
m=classic_light_new(FlipMachine); m.open(); m.found=[m.song('T')]; m.word(m.found[0]+O['REC_TITLE'],m.string('波')); m.tracks(0); m.advance(300)
assert m.face(m.row_labels(0)[0])==('default',21)
m=classic_light_new(FlipMachine); m.open(); m.found=[m.song('T')]; m.word(m.found[0]+O['REC_TITLE'],m.string('Выход')); m.tracks(0); m.advance(300)
assert m.face(m.row_labels(0)[0])==('bold',21); passed()

m=built_with(FlipLengths,dict(THEME='1',LIGHT='1',HIDELONG='0')); m.open(); paths=[m.text(m.get(r+O['REC_PATH'])) for r in m.found]; m.lengths=dict.fromkeys(paths,60); m.lengths[paths[0]]=3725
cached=duration_cache((paths[1],294)); m.files[DUR_CACHE]=cached
m.threads=[]; flip_click(m); text=lambda i: m.nodes[m.row_labels(i)[1]].get('text','') if len(m.row_labels(i))>1 else ''
assert text(0)=='' and text(1)=='4:54'; m.advance(300); assert m.nodes[m.panel()]['visible'] and text(0)=='' and text(1)=='4:54'
assert not m.threads and not m.probed and m.files[DUR_CACHE]==cached and [v[1] for v in m.timers.values()]==[payload_syms['home_counts']]; passed()
assert m.key()==11; m.advance(0); m.advance(300); assert not m.panel() and not m.threads and not m.probed and m.files[DUR_CACHE]==cached
shelf=m.page; m.top=m.node('window','localmusic_page'); view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)])
m.nodes[m.top]['children']=[view]; m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0)
walk=lambda w:[w]+[x for c in m.nodes[w]['children'] for x in walk(c)]; row=next(c for c in m.nodes[view]['children'] if any(m.nodes[w].get('text')=='Long Songs' for w in walk(c)))
f,ctx=m.handler(m.nodes[row]['children'][0],O['EVT_CLICK']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
worker,arg=m.threads[0]; m.call(address=worker,args=(arg,0,0,0),gap=0); m.advance(250); assert duration_pairs(m.files[DUR_CACHE],paths)[paths[0]]==3725
m.page=m.top=shelf; flip_click(m); assert text(0)=='1:02:05' and text(1)=='4:54'; passed()
# Minimal: Centre opens the text list as today, no flip, no buffers.
for theme in '0':
    CONFIG['THEME']=theme
    try: m=FlipMachine()
    finally: del CONFIG['THEME']
    m.open(); frames=len(m.frames); view=m.tracks(0)
    assert not [c for c in m.calls if c[0].startswith('canvas_offline')] and len(m.frames)==frames and not m.panel() and not m.nodes[m.covers()]['visible']
    assert m.nodes[m.nodes[view]['children'][0]]['type']=='list_item' and wbox(m,m.nodes[view]['children'][0])[2]==375 and m.nodes[m.nodes[m.nodes[view]['children'][0]]['children'][0]]['style']=='s_scrlabel_white20c'
    assert m.key()==11; m.advance(0); assert m.nodes[m.covers()]['visible']; passed()
# Under Classic with no depth (out of memory) the text list stays, and Go to Album's lone tracks have no covers to turn.
m=classic_light_new(FlipStarved); m.open(); view=m.tracks(0); assert not m.panel() and not [c for c in m.calls if c[0]=='canvas_offline_create'] and wbox(m,m.nodes[view]['children'][0])[2]==375; passed()
# Out of memory for the turn alone: the text list as well, and only the shelf's frame stays held.
m=classic_light_new(FlipSecond); m.open(); view=m.tracks(0); assert not m.panel() and len(m.frames)==1 and not [c for c in m.calls if c[0]=='canvas_offline_create']; passed()
print(f'Coverflow depth on MIPS: {rest_cost} instructions for the first paint (decoding the covers in reach, then the frame), {turn_cost} for a frame a quarter turn on (payload only; stock drawing mocked)')

# Home's Split pan (DRIFT_*): the cover is box filtered once to its fit zoomed DRIFT_ZOOM_PCT, sharpened
# [-1,6,-1]/4 a side (home_sharpen) and bordered by its edges, and each paint of the art (its own
# image empty) draws the panel from that at the pan's 1/256 px position, cubic B-spline, so it
# moves by fractions of a pixel at a sharpness that hardly changes with the phase. Each axis is a
# linear ping-pong of its own period across the zoom's margin, from the unzoomed crop. One timer
# runs it while Home is on top, lit and still; a step repaints only the panel.
SPLIT=O['HOME_SPLIT_W']; PW=375-SPLIT; X,Y,TICK=O['DRIFT_X_MS'],O['DRIFT_Y_MS'],O['DRIFT_TICK_MS']
m=DepthMachine(); pan_counter=m.u.hook_add(UC_HOOK_BLOCK,count_block,begin=BASE,end=SCRATCH-1)  # before any code is cached
m.budget=80_000_000  # includes the stock code around the filter
m.open(); m.top=m.home; m.word(m.home+O['W_PARENT'],m.wm); np=m.node('window','playing_page')
m.byte(syms['g_playcover_type'],1); m.u.mem_write(syms['g_lastcover_url'],b'/p/A\0')
def paint_home(): m.call(address=HOOKS['widget_on_paint_background'][0],args=(m.home,m.canvas,0,0),gap=0)
def invalidated(): return [(c[1],c[2] and tuple(signed(m.get(c[2]+4*i)) for i in range(4))) for c in m.calls if c[0]=='widget_invalidate_force']
def tex_of(w,h):  # the last cover loaded (opaque) as home_tex leaves it, and its zoomed size
    url,=m.pixels; px=struct.unpack(f'<{w*h}I',bytes(m.u.mem_read(m.pixels[url],w*h*4)))
    fw,fh=(PW,-(-PW*h//w)) if PW*h>290*w else (-(-290*w//h),290); tw,th=fw*O['DRIFT_ZOOM_PCT']//100,fh*O['DRIFT_ZOOM_PCT']//100
    out=[]
    for y in range(th):
        y0=y*h//th; y1=max((y+1)*h//th,y0+1)
        for x in range(tw):
            x0=x*w//tw; x1=max((x+1)*w//tw,x0+1); n=r=g=b=0
            for sy in range(y0,y1,(y1-y0+3)//4):  # at most 4 x 4 samples
                for p in px[sy*w+x0:sy*w+x1:(x1-x0+3)//4]: r+=p&255; g+=p>>8&255; b+=p>>16&255; n+=1
            out.append(0xff000000|r//n|g//n<<8|b//n<<16)
    def sharpen(line):  # home_sharpen: [-1,6,-1]/4 a channel, rounded and clamped, the ends their own neighbours
        return [0xff000000|sum(min(max((6*q-p-n_+2)>>2,0),255)<<s for s,p,q,n_ in ((s,a>>s&255,b>>s&255,c_>>s&255) for s in (0,8,16)))
                for a,b,c_ in zip([line[0]]+line[:-1],line,line[1:]+[line[-1]])]
    rows=[sharpen(out[y*tw:(y+1)*tw]) for y in range(th)]  # across, then down
    cols=[sharpen([rows[y][x] for y in range(th)]) for x in range(tw)]
    rows=[[c_[y] for c_ in cols[:1]+cols+cols[-1:]*2] for y in range(th)]  # the edges a texel left and above, two right and below
    rows=rows[:1]+rows+rows[-1:]*2
    return dict(px=[p for r in rows for p in r],ts=tw+3,u0=(fw-PW)//2,v0=(fh-290)//2,rx=tw-fw,ry=th-fh)
def at(r,period,t): t%=2*period; return r*256*((t if t<period else 2*period-t)>>4)//(period>>4)
def framed(c,t):  # the panel at phase t, as home_render filters it: across each cover row, then down
    u,v=c['u0']*256+at(c['rx'],X,t),c['v0']*256+at(c['ry'],Y,t); ts,px=c['ts'],c['px']
    wx,wy=bspline(u&255),bspline(v&255); i=(v>>8)*ts+(u>>8)  # texel -1, -1 from u, v
    rows=[[tap4(*px[j+x:j+x+4],wx) for x in range(PW)] for j in range(i,i+293*ts,ts)]
    out=[tap4(*k,wy) for y in range(290) for k in zip(*rows[y:y+4])]
    return struct.pack(f'<{len(out)}I',*out)
def drawn():
    n=len(m.draws); m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.art,m.canvas,0,0),gap=0)
    assert len(m.draws)==n+1 and m.draws[-1][3]==(0,0,PW,290) and m.draws[-1][4]&1,m.draws[n:]
    return m.draws[-1][5]
# 319 square: fits 290 and zooms to 319, a texel a pixel; 638 square: each texel 2 x 2 averaged;
# 1914 square: 6 x 6 sampled 3 x 3.
m.art_size=(319,319); m.pixels.clear(); paint_home(); c=tex_of(319,319)
assert m.nodes[m.art]['image']=='' and [signed(m.get(m.art+O[k])) for k in ('W_X','W_Y','W_W','W_H')]==[SPLIT,0,PW,290]
assert (c['u0'],c['v0'],c['rx'],c['ry'])==((290-PW)//2,0,29,29) and not drifts(m)
assert drawn()==framed(c,0) and ('bitmap_lock_buffer_for_write',) in [x[:1] for x in m.calls]
assert drawn()==framed(c,0) and ('bitmap_lock_buffer_for_write',) not in [x[:1] for x in m.calls]  # unmoved: not rendered again
paint_home(); m.advance(0); assert len(drifts(m))==1  # it arms on the next paint
m.calls.clear(); m.advance(TICK); assert set(invalidated())=={(m.home,(SPLIT,0,PW,290))},invalidated()
assert drawn()==framed(c,TICK)!=framed(c,0)  # a tick moves it by a fraction of a pixel
m.advance(1000-TICK); assert drawn()==framed(c,1000) and len(drifts(m))==1; passed()
m.advance(TICK); instructions[0]=0; assert drawn()==framed(c,1000+TICK); frame_cost=instructions[0]
# A stalled loop steps at most DRIFT_MAX_STEP_MS.
tid=next(t for t,v in m.timers.items() if v[1]==payload_syms['home_drift']); m.timers[tid]=(m.now+5000,*m.timers[tid][1:])
m.advance(5000); t=1000+TICK+O['DRIFT_MAX_STEP_MS']; assert drawn()==framed(c,t); passed()
# Another window on top, the screen off, the lock screen or a slide: the next step removes the
# timer and nothing repaints until Home paints again, resuming at the same phase with one timer.
for cover_up in (lambda: setattr(m,'top',np),lambda: m.byte(syms['g_backlight_status'],0),
                 lambda: m.byte(syms['g_lockscreen_pageflag'],1),lambda: setattr(m,'animating',1)):
    cover_up(); m.advance(TICK); assert not drifts(m)
    m.calls.clear(); m.advance(2000); assert not invalidated()
    paint_home(); assert not drifts(m)  # still not showing
    m.top=m.home; m.byte(syms['g_backlight_status'],1); m.byte(syms['g_lockscreen_pageflag'],0); m.animating=0; added=0
    for _ in range(5): m.calls.clear(); paint_home(); added+=sum(x[:2]==('timer_add',payload_syms['home_drift']) for x in m.calls)
    assert len(drifts(m))==1 and added==1 and drawn()==framed(c,t)
    m.advance(400); t+=400; assert drawn()==framed(c,t)
passed()
# Layout (Home or Theme changed) drops the timer and reloads the cover; a new cover keeps the phase,
# and a large one is box filtered.
m.call(address=payload_syms['coverflow_home_layout'],args=(0,0,0,0),gap=0); assert not drifts(m)
paint_home(); assert drawn()==framed(c,t); paint_home(); assert len(drifts(m))==1
m.art_size=(638,638); m.pixels.clear(); m.byte(syms['g_playcover_type'],2)
instructions[0]=0; paint_home(); filter_cost=instructions[0]; c=tex_of(638,638)
assert drawn()==framed(c,t) and len(drifts(m))==1
m.art_size=(1914,1914); m.pixels.clear(); m.byte(syms['g_playcover_type'],1)
instructions[0]=0; paint_home(); big_cost=instructions[0]; m.u.hook_del(pan_counter); c=tex_of(1914,1914); assert drawn()==framed(c,t); passed()
assert frame_cost < 4_200_000, frame_cost
assert filter_cost < 17_000_000 and big_cost < 24_000_000, (filter_cost, big_cost)
# A player cover too long for DRIFT_TEXELS stays still, even with a Coverflow thumbnail that
# could pan; neither arms the timer.
m.art_sizes={'externpic.jpg':(4000,100)}; m.byte(syms['g_playcover_type'],2); m.advance(TICK); paint_home(); m.advance(TICK); paint_home()
assert not drifts(m) and m.nodes[m.art]['image'].endswith('externpic.jpg') and m.get(m.art+O['W_W'])==290*40; passed()
cost_line('home pan frame',frame_cost); cost_line('home filter 638',filter_cost); cost_line('home filter 1914',big_cost)
print(f'Home pan on MIPS: {frame_cost} instructions a frame (every DRIFT_TICK_MS), {filter_cost} and {big_cost} to filter a 638 and a 1914 px cover once (payload only)')
