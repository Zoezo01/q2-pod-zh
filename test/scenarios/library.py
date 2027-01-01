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
# Stock stops the old page's timer only after the slide. A tick in between must leave
# both the widgets and the new page's cover and playback notifications alone.
def library_tick(m,page,name,active):
    info=m.alloc(0x24); m.word(info+O['TIMER_CTX'],page)
    flags=('albumcover_finishflag','g_autochange_flag','g_forcerefresh_flag')
    for flag in flags: m.byte(syms[flag],1)
    assert m.call(address=syms[f'localmusic_{name}_on_timer'],args=(info,0,0,0),gap=0)==8
    refresh='widget_foreach' if name=='artistinfo' else 'table_client_reload'
    assert any(c[0]==refresh for c in m.calls)==active
    assert all(m.u.mem_read(syms[k],1)[0]==int(not active) for k in flags)

def album_widgets(m):
    m.mock('albumcoverinfo_init','widget_foreach','check_focus_first_by_key','widget_get_prop','value_uint32',
           'navbar_show_playgif','table_client_reload','widget_use_style','mclGetPlayStatus','widget_set_text_utf8',
           'tk_snprintf','set_wheelmode_focus_keys','add_albumcover_task','strcpy@GLIBC_2.0','check_albumcover_flag',
           'toolsMd5String','image_base_set_image')
    for query in ('getAlbumByGenre','getAlbumByComposer','getAlbumByArtist'):
        m.handlers[syms[query]]='q:'+query
    m.word(syms['pdeq_albumcoverlist'],m.deque([]))
    m.nodes[m.surface]['name']='table_client'

# Run both stock page inits. Even a song at a valid index must never replace the
# album name, artist or art in the row that Return slides back in.
def album_slide(grid,source,albums,songs):
    m=ArtistMachine(page='album_page',cls=source,rows=1)
    album_widgets(m)
    m.word(syms['album_modetype'],grid)
    page=m.top; m.nodes[m.wm]={'children':[page]}
    ctx=m.alloc(8); m.word(ctx,source); m.word(ctx+4,0 if source==0xf003 else m.row(0))
    m.word(m.row(0)+O['REC_GENRE'],m.string('Rock'))
    m.word(m.row(0)+0x20,m.string('Composer'))
    album=m.song('Blue',4); m.word(album+O['REC_ALBUM'],m.string('Blue'))
    m.found=m.categories_found=[album]
    assert m.call(address=syms['localmusic_album_page_init'],args=(page,ctx,0,0),gap=0)==0
    assert m.get(syms['g_class_type'])==albums
    suffix='1' if grid else ''
    title,artist=(m.node('hscroll_label',f'scrlabel{i}_name{suffix}') for i in (1,2))
    icon=m.node('image','img_icon'+suffix)
    button=m.node('button','btn_tablerow1' if grid else 'btn_table_row',[title,artist,icon])
    row=m.node('table_row',children=[button])
    def bind():
        assert m.call(address=syms['localmusic_album_on_load_data'],args=(m.surface,0,row,0),gap=0)==0
        return m.nodes[title]['text'],m.nodes[artist]['text']
    library_tick(m,page,'album',True)
    assert bind()==('Blue','Artist')
    assert any(c[0]=='toolsMd5String' for c in m.calls)
    m.top=m.node('window','albuminfo_page')
    track=m.song('Track'); m.word(track+O['REC_ARTIST'],m.string('Singer')); m.found=[track]
    m.word(track+O['REC_ALBUM'],m.string('Blue'))
    assert m.call(address=syms['localmusic_albuminfo_page_init'],args=(m.top,albums,0,0),gap=0)==0
    assert m.get(syms['g_class_type'])==songs and m.names(m.get(syms['p_deque_showlist']))==['Track']
    library_tick(m,page,'album',False)
    assert bind()==('Blue','Artist')
    assert not any(c[0] in ('deque_at','toolsMd5String') for c in m.calls)
    m.top=page; m.found=m.categories_found=[m.song('Green',4)]
    front,ctx=m.handler(page,O['EVT_WINDOW_FOREGROUND'])
    assert m.call(address=front,args=(ctx,m.event,0,0),gap=0)==0
    library_tick(m,page,'album',True)
    # All albums keeps its deque. The filtered lists run their query again.
    assert bind()==('Blue' if albums==0xf003 else 'Green','Artist')
    passed()
for grid in (0,1):
    album_slide(grid,0xf003,0xf003,0xff10)
    album_slide(grid,0xf004,0xff01,0xff11)
    album_slide(grid,0xf005,0xff02,0xff14)
    album_slide(grid,0xf006,0xff03,0xff12)

# Artists -> Unknown Artist's own grid -> songs. Its tab sets classinfo to Albums
# while g_class_type stays at Songs until the first Return.
def artist_slide():
    m=QueueMachine(page='localclass_page',cls=0xf004,rows=1)
    album_widgets(m)
    m.mock('widget_focused_widget_in_window','widget_get_window','getFormatString','calloc@GLIBC_2.0')
    m.handlers[payload_syms['stock_artist_grid_trampoline']]='stock_artist_grid'
    m.handlers.pop(syms['artist_refresh_covers'])
    artists=m.top
    library_tick(m,artists,'localclass',True)
    ctx=m.alloc(8); m.word(ctx,0xf004); m.word(ctx+4,m.row(0))
    m.word(m.row(0)+O['REC_ARTIST'],0); m.word(m.row(0)+O['REC_ID'],-1)
    m.found=[m.song('Blue',4)]
    page=m.top=m.node('window','artistinfo_page',[m.node('scroll_view','scroll_view_album')])
    assert m.call(address=syms['localmusic_artistinfo_page_init'],args=(page,ctx,0,0),gap=0)==0
    assert m.get(syms['g_class_type'])==0xff07 and m.get(syms['g_local_classinfo_save'])==0xff01
    library_tick(m,artists,'localclass',False)
    m.call(address=syms['localmusic_localclass_row_bind'],args=(m.surface,0,m.node('table_row'),0),gap=0)
    assert not any(c[0]=='widget_lookup' for c in m.calls)
    library_tick(m,page,'artistinfo',True)
    m.top=m.node('window','albuminfo_page'); m.found=[m.song('Track')]
    assert m.call(address=syms['localmusic_albuminfo_page_init'],args=(m.top,0xff01,0,0),gap=0)==0
    assert m.get(syms['g_class_type'])==0xff11 and m.names(m.get(syms['p_deque_showlist']))==['Track']
    library_tick(m,page,'artistinfo',False)
    m.top=page; m.found=[m.song('Blue',4)]
    front,ctx=m.handler(page,O['EVT_WINDOW_FOREGROUND'])
    assert m.call(address=front,args=(ctx,m.event,0,0),gap=0)==0
    assert m.get(syms['g_class_type'])==0xff01 and m.names(m.get(syms['p_deque_showlist']))==['Blue']
    assert any(c[0]=='widget_foreach' and c[2]==0x4adb68 for c in m.calls)  # covers before the first tick
    library_tick(m,page,'artistinfo',True)
    passed()
artist_slide()
# Stock's Genres page stays on its own rows during the slide and returns to the same table.
def genres_return():
    m=ClassMachine(page='localclass_page',cls=0xf006,rows=6)
    m.nodes[m.wm]={'children':[m.top]}
    m.mock('get_albumcover_listsize','navbar_show_playgif','table_client_reload','widget_focused_widget_in_window',
           'widget_get_prop','value_uint32','check_focus_first_by_key','read_artistype_value')
    m.handlers[syms['getAlbumByGenre']]='q:getAlbumByGenre'
    m.categories_found=[m.song(name,4) for name in ('Blues','Dub','Folk','Jazz','Pop','Rock')]
    for r in m.categories_found: m.word(r+O['REC_GENRE'],m.get(r+O['REC_NAME']))
    assert m.call(address=syms['localmusic_localclass_page_init'],args=(m.top,0xf006,0,0),gap=0)==0
    shown=m.get(syms['p_deque_showlist']); rows=list(m.items(shown))
    m.nodes[m.surface].update(name='table_client',_ringnav_index=4)
    m.word(m.surface+O['TABLE_TOP'],144)
    m.found=[m.song('Album',4)]
    assert m.call(address=syms['load_album_list'],args=(0xf006,m.row(4),0,0),gap=0)==1
    assert m.query[:2]==('getAlbumByGenre','Pop')
    m.word(syms['g_class_type'],0xff03)
    library_tick(m,m.top,'localclass',False)
    albums=m.get(syms['p_deque_showlist'])
    for i in (0,1):  # late refresh, at the only album and one past it
        m.call(address=syms['localmusic_localclass_row_bind'],args=(m.surface,i,m.node('table_row'),0),gap=0)
        assert not any(c[0] in ('deque_at','widget_lookup') for c in m.calls)
    front=next(f for evt,f,_ in m.nodes[m.top]['handlers'] if evt==O['EVT_WINDOW_FOREGROUND'])
    assert m.call(address=front,args=(m.top,m.event,0,0),gap=0)==0
    assert m.get(syms['g_class_type'])==0xf006 and m.get(syms['p_deque_showlist'])==shown and m.items(shown)==rows
    assert albums not in m.deqs and m.selected(m.surface)==4 and m.get(m.surface+O['TABLE_TOP'])==144
    assert [c[0] for c in m.calls].count('music_nagvation_title')==1
    assert 'table_client_reload' in [c[0] for c in m.calls]
    assert not any(c[0] in ('getAllGenre','widget_destroy_children') for c in m.calls)
    # A library write while the album page is open still brings back fresh rows.
    assert m.call(address=syms['load_album_list'],args=(0xf006,m.row(4),0,0),gap=0)==1
    m.word(syms['g_class_type'],0xff03)
    m.word(payload_syms['library_gen'],m.get(payload_syms['library_gen'])+2)
    r=m.song('Soul',4); m.word(r+O['REC_GENRE'],m.get(r+O['REC_NAME'])); m.categories_found.append(r)
    m.mock('table_client_set_on_prepare_row','table_client_set_on_load_data','table_client_set_on_create_row',
           'table_client_ensure_children','table_client_set_rows','table_client_set_yoffset')
    assert m.call(address=front,args=(m.top,m.event,0,0),gap=0)==0
    assert 'getAllGenre' in [c[0] for c in m.calls] and m.names(m.get(syms['p_deque_showlist']))[-1]=='Soul'
    passed()
genres_return()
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
# Reuse the same stack task for a fully populated row and then two null fields.
# Even when the source pointers coincide, the deque must own two separate copies.
shared=m.string('shared')
for offset in (O['REC_NAME'],O['REC_PATH']):
    m.word(m.items(rows)[0]+offset,shared)
    m.word(m.items(rows)[1]+offset,0)
m.call(address=syms['foldercoverinfo_init'],args=(rows,0,0,0),gap=0)
first,second=m.items(m.get(syms['pdeq_albumcoverlist']))
m.byte(shared,0)
assert not m.get(first) and m.u.mem_read(second,12)==bytes(12)
assert m.live=={m.get(first+4),m.get(first+8)} and len(m.live)==2
assert all(m.text(p)=='shared' for p in m.live)
for init in ('foldercoverinfo_init','albumcoverinfo_init'):
    m.call(address=syms[init],args=(m.deque([]),0,0,0),gap=0)
    assert not m.live and not m.items(m.get(syms['pdeq_albumcoverlist']))
passed()
# The cover thread's copy of a task's name (get_ablumcover_info, COVER_NAME_CALL) keeps to the 416 bytes before its pointers.
class CoverNameMachine(SongCoversMachine):
    def hook(self,u,address,size,unused):
        if self.handlers.get(address)!='name:strcpy': return super().hook(u,address,size,unused)
        a,b=[u.reg_read(r) for r in REGS[:2]]; u.mem_write(a,self.text(b).encode()+b'\0'); self.returns(a,clobber=True)
m=CoverNameMachine(); m.handlers.pop(syms['get_ablumcover_info'],None); m.handlers.pop(syms['foldercoverinfo_init'],None)
m.handlers[syms['strcpy@GLIBC_2.0']]='name:strcpy'
name,path=m.alloc(1024),m.alloc(1024)
for text in ('Album','a'*415,'a'*416,'100%s '*150):
    m.call(address=syms['foldercoverinfo_init'],args=(m.deque([m.song(text,kind=4)]),0,0,0),gap=0)
    m.u.mem_write(name,b'\xee'*1024)
    m.call(address=syms['get_ablumcover_info'],args=(0,name,path,0),gap=0)
    got=bytes(m.u.mem_read(name,1024))
    assert got[:got.index(0)]==text.encode()[:415] and got[416:]==b'\xee'*608,text[:9]
    assert m.text(path)=='/p/'+text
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
        for name in ('db_song_row_callback', 'album_row'):
            self.handlers.pop(syms[name])
        self.word(0xa3f74c, 0x1000014)  # malloc and free after lazy binding
        self.handlers[0x1000014] = 'row:malloc'
        self.handlers[syms['calloc@GLIBC_2.0']] = 'row:calloc'
        self.handlers[0x1000010] = 'row:free'
        self.handlers[syms['strcpy@GLIBC_2.0']] = 'row:strcpy'
        self.handlers[syms['strcat@GLIBC_2.0']] = 'row:strcat'
        self.handlers[syms['strdup@GLIBC_2.0']] = 'row:strdup'
        self.handlers[syms['_deque_push_front']] = 'row:front'
        self.handlers[syms['_deque_push_back']] = 'row:push'
        self.handlers[syms['toolsGetFileCreateTime']] = 'row:date'
        self.word(syms['tools_pdeq_directory'], 42)

    def reset_rows(self, fail=False):
        self.live, self.rows, self.frees, self.duplicates = set(), [], 0, 0
        self.fail_copy = fail
        self.lookups = self.counts = self.appends = 0
        self.dates = []

    def run_loop(self, begin, end, sp, regs):
        for r, value in zip(SAVED, regs): self.u.reg_write(r, value)
        self.u.reg_write(UC_MIPS_REG_SP, sp)
        self.u.reg_write(UC_MIPS_REG_GP, 0xa40120)
        self.handlers[end] = 'row:end'
        self.u.emu_start(begin, 0x1000000, count=self.budget)
        assert self.u.reg_read(UC_MIPS_REG_PC) == end

    def hook(self, u, address, size, unused):
        name = self.handlers.get(address, '')
        if not name.startswith('row:'): return super().hook(u, address, size, unused)
        a, b = (u.reg_read(r) for r in REGS[:2])
        result = 0
        if name in ('row:malloc', 'row:calloc', 'row:strdup'):
            if name == 'row:strdup': assert a
            if self.fail_copy is True:
                assert name in ('row:strdup', 'row:calloc') and not self.live
                return self.returns(0, clobber=True)
            if name == 'row:strdup' and a == self.fail_copy:
                return self.returns(0, clobber=True)
            if name == 'row:calloc': result = self.alloc(a*b)
            elif name == 'row:malloc': result = self.alloc(a)
            else: result = self.string(self.text(a))
            self.duplicates += name == 'row:strdup'
            self.live.add(result)
        elif name == 'row:free':
            self.live.remove(a)
            self.frees += 1
        elif name in ('row:strcpy', 'row:strcat'):
            self.appends += name == 'row:strcat'
            u.mem_write(a + (len(self.raw(a)) if name == 'row:strcat' else 0), self.raw(b) + b'\0')
            result = a
        elif name == 'row:end':
            return u.emu_stop()
        elif name == 'row:date':
            self.dates.append(self.raw(a) if a else None)
            result = 1700000000
        elif name == 'row:at':
            assert a == 17
            self.lookups += 1
            result = self.sources[b]
        elif name == 'row:size':
            if a == 17:
                self.counts += 1
                result = len(self.sources)
            else:
                assert a == 42 and self.rows
                result = len(self.rows)
        else:
            assert a == 42
            self.front = name == 'row:front'
            if isinstance(self.fail_copy, str): self.fail_copy = self.get(b + O[self.fail_copy])
            row = self.alloc(O['REC_SIZE'])
            self.rows.append(row)
            ok = self.alloc(4)
            self.nested(0x5ca0ec, row, b, ok)
            assert self.get(ok) == 1
        self.returns(result, clobber=True)

    def read(self, callback, values, fail_column=None, artist=None):
        self.reset_rows()
        self.calls.clear()
        # A preceding call can leave any bytes in the stack row, including the flag's padding.
        self.u.mem_write(0x7000f000 - 136, b'\xa5' * 136)
        args = self.alloc(4 * len(values))
        strings = [self.string(v) if v is not None else 0 for v in values]
        if fail_column is not None: self.fail_copy = strings[fail_column]
        for i, s in enumerate(strings): self.word(args + 4*i, s)
        context = self.string(artist) if artist is not None else 0
        assert self.call(address=callback, args=(context, len(values), args, 0), gap=0) == 0
        for s in strings:
            if s: self.byte(s, 0)
        return self.copied_row()

    def copied_rows(self):
        rows = [list(struct.unpack('<22I', self.u.mem_read(row, O['REC_SIZE']))) for row in self.rows]
        assert sorted(self.live) == sorted(s for words in rows for s in words[1:12] if s)
        for words in rows:
            words[1:12] = [self.raw(s) if s else None for s in words[1:12]]
        return rows

    def copied_row(self):
        rows = self.copied_rows()
        assert len(rows) <= 1
        return rows[0] if rows else None

stock_rows, new_rows = LibraryRowMachine(False), LibraryRowMachine(True)
# Compare bytes with stock's, truncated UTF-8 too; a mark stock folds into a letter that takes none, which leaves
# broken UTF-8 or another letter, stays as it is.
# Even a name full of marks needs no moves of the remaining suffix.
voiced, semi = b'\xe3\x82\x99', b'\xe3\x82\x9a'
for raw in (b'', b'Track 01.flac', voiced, semi + voiced, b'x' + voiced + semi, b'\xff' + voiced,
            'か\u3099は\u309a'.encode() * 20, '音楽'.encode() + voiced[:2], b'a\xe3', b'b\xe3\x82\x9b',
            'タ\u3099'.encode()):
    results = []
    for m in (stock_rows, new_rows):
        buf = m.alloc(len(raw) + 2)
        m.u.mem_write(buf, raw + b'\0!')
        m.calls.clear()
        m.call(address=syms['tools_fix_kana_combining_marks'], args=(buf, 0, 0, 0), gap=0)
        assert m.u.mem_read(buf + len(raw) + 1, 1) == b'!'
        results.append(m.raw(buf))
    own = {semi + voiced: semi + voiced, b'x' + voiced + semi: b'x' + voiced + semi,
           b'\xff' + voiced: b'\xff' + voiced, 'タ\u3099'.encode(): 'ダ'.encode()}.get(raw)
    assert results[1] == (results[0] if own is None else own) and (own is None or results[0] != own), raw
    assert not any(c[0] in ('memmove', 'strlen@GLIBC_2.0') for c in new_rows.calls)

song = ['92', 'song.flac', '/m/song.flac', 'Album', 'Éva', 'Rock', 'Title', 'Writer', 'Band',
        '20000102', '7', '2', '301', '412', '1760000000', '82', '280', '96000']
for callback, values in ((0x509ed8, song), (0x509ed8, song[:3] + [None, '', None, '歌', '', None] + song[9:]),
                         (0x509ed8, [song[0], *([None] * 8), *song[9:]]),
                         (0x50a248, ['19', 'Band']), (0x50a3b4, ['20', 'Singer']),
                         (0x50a4e8, ['21', 'Album', 'Singer', 'Genre', '/path']),
                         (0x50a6dc, ['22', 'Composer']), (0x50a810, ['23', 'Genre']),
                         (0x50a944, ['24', 'Album', 'Singer', '/path']),
                         (0x50ab70, ['25', 'Album', 'Singer', '/path', 'Band'])):
    original = stock_rows.read(callback, values)
    current = new_rows.read(callback, values)
    assert current and current == original, hex(callback)
    assert sum(c[0] == 'atoi@GLIBC_2.0' for c in stock_rows.calls) == (9 if len(values) == 18 else 1)
    assert not any(c[0] == 'atoi@GLIBC_2.0' for c in new_rows.calls)
    assert stock_rows.frees == len(stock_rows.live) and new_rows.frees == 0, hex(callback)
    assert new_rows.duplicates == len(new_rows.live)
    assert not any(c[0] == 'memset' and c[3] == O['REC_SIZE'] for c in new_rows.calls)
    assert new_rows.read(callback, values[:-1]) is None
    if len(values) != 18:
        for empty in ('', None): assert new_rows.read(callback, [values[0], empty, *values[2:]]) is None
# Keep libc's conversion for signed, mixed and potentially overflowing fields.
mixed = ['-1', *song[1:9], '2000', '07/10', '+2', '0', '00041', '2147483648', '0', '280', '44100']
assert new_rows.read(0x509ed8, mixed) == stock_rows.read(0x509ed8, mixed)
assert sum(c[0] == 'atoi@GLIBC_2.0' for c in new_rows.calls) == 4
assert new_rows.read(0x509ed8, song[:9] + [None]*9) == stock_rows.read(0x509ed8, song[:9] + ['0']*9)
# Album and title share one column and artist and composer another. A failed strdup
# leaves only its fields empty, and the other copies survive SQLite reusing the columns.
album_values = ['24', 'Album', 'Singer', '/path']
for col, fields in ((1, (4, 5)), (2, (6, 8)), (3, (3,))):
    expected = stock_rows.read(0x50a944, album_values)
    for field in fields: expected[field] = None
    assert new_rows.read(0x50a944, album_values, fail_column=col) == expected
for callback, values, artist in ((0x50a944, album_values, 'Singer'), (0x50ab70, album_values + ['Band'], 'Band')):
    assert new_rows.read(callback, values, artist=artist) == stock_rows.read(callback, values, artist=artist)
    assert new_rows.read(callback, values, artist='Other') is None
    # A missing artist skips straight to the instruction after the row address.
    missing = values.copy()
    missing[values.index(artist)] = ''
    assert new_rows.read(callback, missing, artist=artist) == stock_rows.read(callback, missing, artist=artist)
passed()

# Both walkers first test for CUE sheets, then check the audio formats.
# Stop at the format call to inspect its actual argument, or at the early
# readdir for an empty suffix. Short names can include bytes of the dirent.
def listing_suffix(m, scan, cue, kind, filename):
    sp, entry = 0x7000e000, m.alloc(280)
    data = b'\xa5' * 9 + b'\0' + bytes([kind]) + filename + b'\0'
    m.u.mem_write(entry, data)
    m.word(sp + (56 if scan else 64), 0xa40120)
    if cue:
        begin, end = (0x5da668, 0x5da6a8) if scan else (0x5d8908, 0x5d8948)
        m.u.reg_write(UC_MIPS_REG_V0, entry)
        regs = (0, 0, 0, 0, sp + 3380) if scan else (0, 0, sp + 3492)
    else:
        begin, end = (0x5da924, 0x5da9ac) if scan else (0x5d8bd0, 0x5d8c5c)
        regs = (entry + 11, 0, 0, entry, kind) if scan else (0, 0, entry, 0, 0, kind)
    rejected = not cue and kind == 8 and data[7 + len(filename)] == 0
    if rejected: end = 0x5da770 if scan else 0x5d8a10
    m.calls.clear()
    m.run_loop(begin, end, sp, regs)
    del m.handlers[end]
    assert m.u.mem_read(entry, len(data)) == data
    assert m.u.reg_read(UC_MIPS_REG_GP) == 0xa40120
    if not cue: assert m.u.reg_read(SAVED[0]) == entry + 11
    if m is new_rows:
        assert sum(c[0].startswith('strlen@') for c in m.calls) == 1
        assert not any(c[0].startswith('strncpy@') for c in m.calls)
    if rejected: return None
    arg = m.u.reg_read(REGS[1])
    if m is new_rows: assert entry <= arg < entry + len(data)
    return m.raw(arg)

for scan in (False, True):
    for cue, kind in ((True, 8), (False, 4), (False, 8)):
        for name in (b'', b'.', b'..', b'xyz', b'abcd', b'.mp3', b'.flac', b'a.CUE', b'book.M4B',
                     b'.a.bc', b'x.ab.c', b'x.flac.', b'.x...', b'a.\xffmp3', b'a' * 250 + b'.flac',
                     '音楽'.encode(), '歌.曲'.encode()):
            original = listing_suffix(stock_rows, scan, cue, kind, name)
            assert listing_suffix(new_rows, scan, cue, kind, name) == original, (scan, cue, kind, name)

# Run both stock CUE passes through the push, erase and call to the parser.
class CueMachine(LibraryRowMachine):
    def __init__(self, patched):
        super().__init__(patched)
        self.handlers[syms['deque_size']] = 'row:size'
        self.handlers[syms['_deque_push_back']] = 'cue:push'
        self.mock('strstr@GLIBC_2.0')
        for n in ('deque_begin', 'deque_end', 'iterator_equal', 'iterator_next', 'iterator_get_pointer', 'deque_erase'):
            self.handlers[syms[n]] = 'cue:' + n
        self.handlers[0x5d6efc] = 'cue:parse'

    def hook(self, u, address, size, unused):
        name = self.handlers.get(address, '')
        if not name.startswith('cue:'): return super().hook(u, address, size, unused)
        sp = u.reg_read(UC_MIPS_REG_SP)
        a, b, c, d = (u.reg_read(r) for r in REGS)
        args = [a, b, c, d] + [self.get(sp + 4*k) for k in range(4, 14)]

        def position(i): return [i + 100*k for k in range(7)]
        def write(i): u.mem_write(a, struct.pack('<7I', *position(i)))

        result = 0
        if name == 'cue:push':
            assert a == 17 and self.pushed is None
            self.pushed, self.borrowed = self.raw(b), b == self.entry + 11
        elif name == 'cue:parse':
            self.parsed = self.raw(a), self.raw(b), self.raw(c), d
            result = self.success
        elif name in ('cue:deque_begin', 'cue:deque_end'):
            assert b == 17
            write(0 if name == 'cue:deque_begin' else len(self.sources))
        else:
            offset = {'cue:deque_erase': 2, 'cue:iterator_next': 1}.get(name, 0)
            i = args[offset]
            assert args[offset:offset+7] == position(i)
            if name == 'cue:iterator_equal':
                assert args[7:] == position(len(self.sources))
                result = i == len(self.sources)
            elif name == 'cue:iterator_next': write(i + 1)
            elif name == 'cue:iterator_get_pointer':
                self.lookups += 1
                result = self.sources[i]
            else:
                assert b == 17 and self.erased is None
                self.erased = i
                self.byte(self.sources[i], 0)  # the deque's copy dies here
                write(i)
        self.returns(result, clobber=True)

    def collect(self, scan, filename, kind=8):
        sp, cue = 0x7000e000, 0x5da668 if scan else 0x5d8908
        self.pushed, self.borrowed = None, False
        data = bytes(10) + bytes([kind]) + filename.encode() + b'\0'
        self.entry = self.alloc(len(data))
        self.u.mem_write(self.entry, data)
        self.word(sp + (56 if scan else 64), 0xa40120)
        formats = self.string('.cue.CUE')
        regs = (0, 0, 17, self.entry, 0, 0, 0, formats) if scan else (0, 0, 0, 0, 17, 0, formats, 0, self.entry)
        self.run_loop(cue - 40, cue - 20, sp, regs)
        self.u.reg_write(UC_MIPS_REG_V0, self.entry)
        self.calls.clear()
        self.run_loop(cue, cue - 20, sp, ())
        assert self.u.mem_read(self.entry, len(data)) == data
        self.byte(self.entry + 11, 0)  # readdir can immediately reuse the name
        return self.pushed

    def find(self, scan, song, sheets, success):
        self.reset_rows()
        self.erased = self.parsed = None
        self.sources = list(map(self.string, sheets))
        self.success = success
        sp = 0x7000e000
        self.u.mem_write(sp, b'\xa5' * 3608)
        self.word(sp + (56 if scan else 64), 0xa40120)
        regs = (self.string(song), self.string('/m'), *((17, 0, 8) if scan else (0, 0, 17, 8)))
        if scan: setup, read, begin, miss = 0x5da754, 0x5da76c, 0x5dac10, 0x5da9c8
        else: setup, read, begin, miss = 0x5d89f0, 0x5d8a0c, 0x5d8ed0, 0x5d8c78
        self.run_loop(setup, read, sp, regs)
        del self.handlers[read]
        self.calls.clear()
        def stem(s): return s.encode()[:1023].rsplit(b'.', 1)[0]
        match = next((i for i, s in enumerate(sheets) if stem(s) == stem(song)), None)
        self.run_loop(begin, read + 4 if success and match is not None else miss, sp, ())
        assert self.erased == match and self.counts == 1
        return self.erased, self.parsed

old_cue, new_cue = CueMachine(False), CueMachine(True)
for scan in (False, True):
    for filename, kind in (('song.mp3', 8), ('dir.cue', 4), ('曲.CUE', 8),
                           ('a'*1019 + '.cue', 8), ('b'*1020 + '.cue', 8)):
        original = old_cue.collect(scan, filename, kind)
        assert new_cue.collect(scan, filename, kind) == original
        assert original == (filename.encode()[:1023] if kind == 8 and filename.lower().endswith('.cue') else None)
        assert new_cue.borrowed == (original is not None and len(filename.encode()) < 1024)
        assert not any(c[0] == 'memset' for c in new_cue.calls)
        assert sum(c[0].startswith('snprintf@') for c in new_cue.calls) == int(len(filename.encode()) >= 1024)
    for song, sheets in (('a.flac', []), ('a.flac', ['A.cue', 'ab.cue', 'a.b.cue']),
                         ('live.音楽.flac', ['live.cue', 'live.音楽.CUE', 'live.音楽.cue']),
                         ('.mp3', ['.cue']), ('nodot', ['nodot']), ('mix.flac', ['mix.cue'] * 2),
                         ('last.mp3', [str(i) + '.cue' for i in range(20)] + ['last.Cue']),
                         ('x'*600 + '.flac', ['x'*600 + '.cue']), ('y'*1023 + 'a', ['y'*1023 + 'b'])):
        for success in (0, 1):
            original = old_cue.find(scan, song, sheets, success)
            assert new_cue.find(scan, song, sheets, success) == original
            erased, parsed = original
            assert new_cue.lookups == (len(sheets) if erased is None else erased + 1)
            assert sum(c[0] == 'memset' for c in new_cue.calls) == int(bool(parsed))
            assert sum(c[0].startswith('snprintf@') for c in new_cue.calls) == int(bool(parsed))
            assert not any(c[0] == 'memcpy' and c[3] == 28 for c in new_cue.calls)
            if parsed: assert parsed == (b'/m', b'/m/' + sheets[erased].encode()[:511], song.encode(), scan)

# Run a directory or playlist entry up to the next readdir.
# Spoil the stack and dirent before reading what the deque kept.
def listing_row(m, kind, directory, filename, fail=False, scan=False):
    m.reset_rows(fail)
    sp, entry, dest = 0x7000e000, m.alloc(max(280, 12 + len(filename.encode()))), m.alloc(4)
    m.u.mem_write(sp, b'\xff' * 3608)
    m.u.mem_write(entry + 11, filename.encode() + b'\0')
    m.word(dest, 42)
    if scan:
        begin, end = 0x5daa1c, 0x5da76c
        m.byte(entry + 10, kind)
        regs = (entry + 11, m.string(directory), 17, entry, kind)
        m.word(sp + 56, 0xa40120)
        m.word(sp + 3424, dest - 23896)
    elif kind == 0:  # toolsGetDirectoryM3u8
        begin, end = 0x5d99a8, 0x5d9984
        m.u.reg_write(UC_MIPS_REG_V0, entry)
        regs = (0, 0, 0, 42, m.string(directory), m.string('.m3u8'), m.string('/'), m.string('%s') + 1180)
        m.word(sp + 16, 0xa40120)
    else:
        begin, end = (0x5d92d8 if kind == 1 else 0x5d8ccc), 0x5d8a0c
        m.byte(entry + 10, kind)
        regs = (entry + 11, m.string(directory), entry, dest)
        m.word(sp + 64, 0xa40120)
    # Include format detection for real names. Images reuse the suffix after
    # the audio test misses. A folder's last four bytes can split a UTF-8 character.
    if kind == 4 or filename.endswith(('.mp3', '.flac', '.jpg', '.jpeg')):
        begin = 0x5da924 if scan else 0x5d8bd0
        m.mock('strstr@GLIBC_2.0')
        m.handlers[syms['deque_size']] = 'row:size'
        m.sources = []  # no CUE sheets
        m.word(sp + (3428 if scan else 3540), m.string('.mp3 .flac'))
        if not scan:
            if kind == 1: m.byte(entry + 10, 8)
            regs += (17, 8 if kind == 1 else kind)
            m.word(sp + 3536, m.string('.jpg .jpeg'))
    m.calls.clear()
    m.run_loop(begin, end, sp, regs)
    if kind and not fail:
        # Only the path check reads the directory now. A rejected name never needs it.
        reads = sum(c[0].startswith('strlen@') and c[1] == regs[1] for c in m.calls)
        assert reads == (2 if m is stock_rows and m.appends else int(bool(m.rows)))
    assert m.raw(entry + 11) == filename.encode()
    if scan: assert m.u.mem_read(sp + 1088, 1024) == b'\xff' * 1024
    elif kind: assert m.u.mem_read(sp + 0x848, 0x400) == b'\xff' * 0x400  # just past the second buffer
    m.u.mem_write(sp - 1024, bytes(3608 + 1024))
    m.byte(entry + 11, 0)
    if m.rows: assert m.front == (kind == 4)
    return m.copied_row()

for kind, directory, filename in ((8, '/m', 'か\u3099.flac'), (4, '/m/', 'Sub'), (1, '/m', 'cover.jpg'),
                                  (1, '/m/', 'front.live.jpeg'), (8, '/' + 'a'*1019, 'x'), (4, '/' + 'a'*1020, 'x'),
                                  (1, '/' + 'a'*1018 + '/', 'x'), (1, '/' + 'a'*1019 + '/', 'x'),
                                  (4, '/', '音楽'), (8, '/歌/', 'か\u3099.mp3'),
                                  (0, '/m', '歌.live.m3u8'), (0, '/m/', 'Mix.M3U'), (0, '/', '.m3u8'),
                                  (0, '/' + 'a'*503, 'x.m3u8')):
    original = listing_row(stock_rows, kind, directory, filename)
    current = listing_row(new_rows, kind, directory, filename)
    assert current and current == original
    assert new_rows.frees == 0 and stock_rows.frees == len(new_rows.live)
    assert new_rows.duplicates == len(new_rows.live)
    if kind and current[3]:
        assert stock_rows.appends == 2 - directory.endswith('/') and not new_rows.appends
        assert current[3] == (directory.rstrip('/') + '/' + filename).encode()
    if kind == 0:
        assert current[2:4] == [filename.rsplit('.', 1)[0].encode(), (directory + '/' + filename).encode()]
        assert stock_rows.appends == 2 and not new_rows.appends
        assert sum(c[0].startswith('strrchr@') for c in new_rows.calls) == 1
        assert not any(c[0] == 'memset' and c[3] == 512 for c in new_rows.calls)
    if kind == 8 and directory == '/m': assert current[2:4] == ['が.flac'.encode(), ('/m/' + filename).encode()]
    if filename == 'x': assert bool(current[3]) == (len(directory) == 1020)
    for field in ('REC_NAME', 'REC_PATH'):
        expected = current.copy()
        expected[O[field] // 4] = None
        assert listing_row(new_rows, kind, directory, filename, fail=field) == expected
        assert not new_rows.frees
    assert listing_row(new_rows, kind, directory, filename, fail=True)[2:4] == [None, None]
    assert not new_rows.live and not new_rows.frees
assert listing_row(new_rows, 0, '/' + 'a'*504, 'x.m3u8') is None and not new_rows.frees
# Even an oversized directory entry cannot overrun the borrowed name buffer.
assert listing_row(new_rows, 8, '/m', 'x'*1023)[2:4] == [b'x'*1023, None]
assert listing_row(new_rows, 8, '/m', 'x'*1024) is None and not new_rows.live

# Unlike Folder view, the recursive walk keeps the dirent name byte for byte.
# A song takes the date of the original path even when the deque can't copy it.
for kind, directory, filename in ((8, '/m', 'か\u3099.flac'), (4, '/m/', 'Sub'), (8, '/', '音楽.mp3'),
                                  (4, '/' + 'a'*1019, 'x'), (8, '/' + 'a'*1020, 'x')):
    original = listing_row(stock_rows, kind, directory, filename, scan=True)
    current = listing_row(new_rows, kind, directory, filename, scan=True)
    assert original == current and current[2] == filename.encode()
    dates = [current[3]] if kind == 8 else []
    assert new_rows.dates == stock_rows.dates == dates
    assert current[20] == (1700000000 if dates else 0)
    assert not new_rows.frees and not new_rows.appends
    assert stock_rows.frees == new_rows.duplicates == len(new_rows.live)
    assert not any(c[0] == 'memset' and c[3] == 1024 for c in new_rows.calls)
    for field in ('REC_NAME', 'REC_PATH', True):
        expected = current.copy()
        if field is True: expected[2:4] = [None, None]
        else: expected[O[field] // 4] = None
        assert listing_row(new_rows, kind, directory, filename, fail=field, scan=True) == expected
        assert new_rows.dates == dates and not new_rows.frees
passed()

# Each entire queue loop, including non-songs on both sides of the selected song.
# The name/CUE or name/path match uses the destination's size after the push.
def queue_rows(m, begin, kinds, sparse, first=None, fail=False):
    m.reset_rows(fail)
    m.calls.clear()
    m.handlers[syms['deque_at']] = 'row:at'
    m.handlers[syms['deque_size']] = 'row:size'
    name, path, title = m.string('歌.flac'), m.string('/m/歌.flac'), m.string('Title')
    strings = [title, name, path, title] + [0 if sparse else m.string(str(i)) for i in range(7)]
    m.sources = [m.alloc(O['REC_SIZE']) for _ in kinds]
    for source, kind in zip(m.sources, kinds):
        m.u.mem_write(source, struct.pack('<22I', *range(100, 122)))
        m.word(source + 84, 0xaabbccdd)  # only the low byte belongs to the song
        m.word(source + O['REC_TYPE'], kind)
        for i, value in enumerate(strings, 1): m.word(source + 4*i, value)
    # Normally the earlier songs have another name. Also exercise a matching name
    # with another path or CUE start, and two matching occurrences in a row.
    previous = m.string('Earlier.flac')
    songs = [s for s, kind in zip(m.sources, kinds) if kind == 8]
    chosen = len(songs) - 1 if first is None else first
    for source in songs[:chosen]:
        if first is None: m.word(source + O['REC_NAME'], previous)
        else:
            m.word(source + O['REC_PATH'], previous)
            m.word(source + O['REC_CUE_START'], 119)
    sp, src = 0x7000e000, m.alloc(4)
    m.word(src, 17)
    m.u.mem_write(sp, b'\xff' * 3600)
    m.word(sp + 16, 0xa40120)
    m.word(sp + 24, 0xf001)
    # s1..s7, s8. Start with no selected position (-1) in s3 or s1.
    if begin == 0x522314: regs = (42, 0, 0xf001, 0, src, sp + 24, 0, 0)
    elif begin == 0x524dfc: regs = (-1, 42, 0, src, 0, sp + 3500, name, path)
    elif begin == 0x529960: regs = (-1, 0, 42, src, name, 118, 0xf001, sp + 24)
    else: regs = (0xf001, 0, -1, 42, src, name, 118, sp + 24)
    m.run_loop(begin, begin + 24, sp, (0, *regs))
    if songs and begin != 0x522314:
        assert m.u.reg_read(SAVED[3 if regs[2] == -1 else 1]) == chosen
    for s in [*strings, previous]:
        if s: m.byte(s, 0)
    return m.copied_rows()

for begin in (0x517d18, 0x521dc4, 0x522314, 0x524dfc, 0x529960):
    for kinds, sparse in (([4, 8, 1, 4, 8], False), ([8], True), ([4], False), ([], False)):
        original = queue_rows(stock_rows, begin, kinds, sparse)
        current = queue_rows(new_rows, begin, kinds, sparse)
        assert current == original and len(current) == kinds.count(8), hex(begin)
        assert new_rows.counts == 1 and stock_rows.counts == len(kinds) + 1
        assert new_rows.lookups == len(kinds) and stock_rows.lookups == len(kinds) + kinds.count(8)
        assert new_rows.frees == 0 and new_rows.duplicates == len(new_rows.live) == stock_rows.frees
        assert not any(c[0] in ('memcpy', 'memset') for c in new_rows.calls)
        assert all(row[-1] == 0xdd for row in current)
    kinds = [8, 4, 8, 8]
    expected = queue_rows(stock_rows, begin, kinds, False, first=1)
    assert queue_rows(new_rows, begin, kinds, False, first=1) == expected
    # The push can fail to duplicate the name. Selection still reads the borrowed
    # name, and the deque owns every other field after the sources are erased.
    for row in expected: row[O['REC_NAME'] // 4] = None
    assert queue_rows(new_rows, begin, kinds, False, first=1, fail='REC_NAME') == expected
    assert new_rows.frees == 0 and new_rows.duplicates == 10 * len(expected)
passed()

# Assign over populated rows, including the online fields that SQLite never fills.
# A sparse source and a failed strdup must both leave the old pointers cleared.
m = new_rows
m.reset_rows()
for copy, size, fields in ((0x5ca0ec, O['REC_SIZE'], 11), (0x5c9edc, 12, 2)):
    src, dst, ok = m.alloc(size), m.alloc(size), m.alloc(4)
    for step, fail in ((1, False), (2, False), (1, True), (1, False)):
        old = len(m.live)
        m.duplicates = m.frees = 0
        m.fail_copy = fail
        if fields == 11:
            for off in (0, *range(48, 84, 4)):
                m.word(src + off, 100 + off)
                m.word(dst + off, 0xffffffff)
        for i in range(1, fields + 1):
            m.word(src + 4*i, m.string(f'field {i}') if i % step == 0 else 0)
        flags = 84 if fields == 11 else 0
        m.word(src + flags, 0xaabbccdd)
        m.word(dst + flags, 0xffffffff)
        m.word(ok, 0)
        m.call(address=copy, args=(dst, src, ok, 0), gap=0)
        assert m.get(ok) == 1 and m.frees == old
        if fields == 11:
            assert all(m.get(dst + off) == 100 + off for off in (0, *range(48, 84, 4)))
        assert m.get(dst + flags) == (0xdd if fields == 11 else 0xccdd)
        assert m.duplicates == len(m.live) == (0 if fail else fields // step)
        for i in range(1, fields + 1):
            value = m.get(dst + 4*i)
            if not fail and i % step == 0:
                assert value in m.live and m.text(value) == f'field {i}'
            else:
                assert not value
    # Failure to copy one field leaves its slot clear and later fields independent.
    m.fail_copy = m.get(src + 4)
    m.call(address=copy, args=(dst, src, ok, 0), gap=0)
    assert not m.get(dst + 4) and len(m.live) == fields - 1
    assert all(m.get(dst + 4*i) in m.live for i in range(2, fields + 1))
    # As in V1.39, self-assignment frees the old strings and reads a cleared source.
    m.fail_copy = False
    m.call(address=copy, args=(dst, dst, ok, 0), gap=0)
    assert not m.live and m.u.mem_read(dst, size) == bytes(size)
passed()
