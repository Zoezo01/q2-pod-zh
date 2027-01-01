"""Playback settings: stock's rows and ours, Library & Folders, Album View, Artists and embedded art."""
from q2emu import *

# Stock V1.39's buttons keep their ids. Each group reopens playset_page and leaves the next open on Playback.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',{'XFADE':'1'},stock_rows=13)
assert texts()==['Crossfade: 5 s','Smooth Crossfade','Resume & Skip','Volume','DSE','Channels','Audio Output','Library & Folders']
assert icons==['playset_gapless','playset_gapless','playset_memplay','playset_maxvol','playset_eq','playset_balance','playset_noplay','playset_folderjump']
assert m.nodes[rows[1]]['visible'] and click(1)==[(1,'Q2POD','XFADESMOOTH')] and switch_image(m,rows[1])=='switch_on'
for i in range(2,8):
    assert m.handler(m.nodes[rows[i]]['children'][0],O['EVT_CLICK'])==(payload_syms['playset_open'],i-1)
    assert click(i)==[] and m.opened[-1]==('playset/playset_page',None) and m.get(payload_syms['playset_sub'])==0
for sub,order in [(PLAY_RESUME,[6,13,12,14]),(PLAY_DSE,list(range(13,19))),(PLAY_CHANNELS,[10,13,14,15,16]),
                  (PLAY_OUTPUT,[8,1,13,4,5]),(PLAY_VOLUME,[13,14,0,9,15])]:
    m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=sub)
    assert [(m.entries+rows).index(c) for c in m.nodes[m.settings_view]['children']]==order
assert texts()==['playset_maxvol','playset_bootvol','Night Listening: Off']
assert [click(0),m.opened[-1],click(1),m.opened[-1]]==[[],('playset/maxvol_page',None),[],('playset/bootvol_page',None)]
# DAC Boost starts on. Only a confirmed restart changes the next boot's choice.
for config,on in (({},1),({'DACBOOST':'0'},0),({'DACBOOST':'1'},1)):
    m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',config,stock_rows=13,sub=PLAY_OUTPUT,cls=RestartMachine)
    assert texts()==['DAC Boost (+1 dB)'] and icons==['playset_gain']
    assert switch_image(m,rows[0])==('switch_on' if on else 'switch_off')
    m.handlers[payload_syms['stock_reboot_trampoline']]='stock_reboot'
    for answer in (0,10):
        m.prompts=[]; m.answer=answer
        assert click(0)==([(1-on,'Q2POD','DACBOOST')] if answer else []) and m.prompts==['Restart to apply?']
        assert [c[0] for c in m.calls if c[0] in ('write_int_config','stock_reboot')]==(['write_int_config','stock_reboot'] if answer else [])
# Enlarged Album Art, now in Now Playing, still flips stock's byte and key.
m,rows,texts,icons,click=settings_page('display','scroll_view_display',sub=DISPLAY_PLAYING)
assert texts()[4]=='playset_covermode'
m.byte(syms['g_bigcovermode'],0)
assert click(4)==[(1,'PLAYSET','COVERMODE')] and m.u.mem_read(syms['g_bigcovermode'],1)==b'\1' and switch_image(m,rows[4])=='switch_on'
assert click(4)==[(0,'PLAYSET','COVERMODE')] and m.u.mem_read(syms['g_bigcovermode'],1)==b'\0' and switch_image(m,rows[4])=='switch_off'
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_LIBRARY)
assert texts()==['Album View: List','Artist View: Cover Flow','Playlist View: Cover Flow','Recently Added: Songs',
                 'Show in Library','Tags & Sorting','Folder Root: Card','playset_foldercover']
assert m.nodes[m.settings_view]['children']==rows
for i,sub in ((4,5),(5,DISPLAY_TAGS)):
    assert m.handler(m.nodes[rows[i]]['children'][0],O['EVT_CLICK'])==(payload_syms['display_open'],sub)
# Album View controls stock's album_modetype and PLAYSET ALBUMTYPE. Recently Added keeps its own choice.
assert click(0)==[(1,'PLAYSET','ALBUMTYPE')] and m.get(syms['album_modetype'])==1 and texts()[0]=='Album View: Grid'
assert click(3)==[(1,'Q2POD','ADDEDALBUMS')] and texts()[3]=='Recently Added: Albums'
assert click(3)==[(0,'Q2POD','ADDEDALBUMS')] and texts()[3]=='Recently Added: Songs'
assert m.get(syms['album_modetype'])==1 and texts()[0]=='Album View: Grid'
assert click(0)==[(0,'PLAYSET','ALBUMTYPE')] and m.get(syms['album_modetype'])==0 and texts()[0]=='Album View: List'
m.byte(syms['g_foldercover_flag'],0)
assert click(7)==[(1,'PLAYSET','FOLDERCOVER')] and m.u.mem_read(syms['g_foldercover_flag'],1)==b'\1' and switch_image(m,rows[7])=='switch_on'
assert click(7)==[(0,'PLAYSET','FOLDERCOVER')] and switch_image(m,rows[7])=='switch_off'
m,rows,texts,icons,click=settings_page('display','scroll_view_display',sub=DISPLAY_TAGS)
assert texts()==['Artists: Artist','Split Artists','Split Genres','Artist Album Order: Year','Year Order: Newest First','Disc Headings']
assert click(3)==[(1,'Q2POD','ARTISTAZ')] and texts()[3]=='Artist Album Order: A–Z'
assert click(3)==[(0,'Q2POD','ARTISTAZ')] and texts()[3]=='Artist Album Order: Year'
assert click(4)==[(1,'Q2POD','YEAROLD')] and texts()[4]=='Year Order: Oldest First'
assert click(4)==[(0,'Q2POD','YEAROLD')] and texts()[4]=='Year Order: Newest First'
assert switch_image(m,rows[5])=='switch_on' and click(5)==[(0,'Q2POD','DISCHEADINGS')] and switch_image(m,rows[5])=='switch_off'
assert click(0)==[(1,'PLAYSET','ARTISTTYPE')] and m.get(syms['artist_type'])==1 and texts()[0]=='Artists: Album Artist'
assert click(0)==[(0,'PLAYSET','ARTISTTYPE')] and m.get(syms['artist_type'])==0; passed()
# Artists is Album Artist until a choice is saved (read_artistype_value); a saved Artist stays.
for config,want in (({},1),({'ARTISTTYPE':'0'},0),({'ARTISTTYPE':'1'},1)):
    a=Machine(); a.config.update(config); a.word(syms['artist_type'],7)
    a.call(address=HOOKS['read_artistype_value'][0],args=(0,0,0,0),gap=0)
    assert a.get(syms['artist_type'])==want and a.config_reads[-1][1:3]==('PLAYSET','ARTISTTYPE'),config
passed()
# A FLAC's "ALBUM ARTIST" comment (foobar2000's spelling) when stock's libtag found no ALBUMARTIST (ringnav_music_info).

t=TagMachine({'/mnt/mmc/a.flac':flac(b'ARTIST=Chikoi The Maid',b'Album Artist=Chikoi The Maid',picture=70000),
              '/mnt/mmc/b.flac':flac(b'ARTIST=Evan Call'),'/mnt/mmc/c.FLAC':flac(b'ALBUM ARTIST='+b'x'*300),
              '/mnt/mmc/d.mp3':flac(b'ALBUM ARTIST=No')})
t.files['/mnt/mmc/e.flac']=flac(b'METADATA_BLOCK_PICTURE='+b'A'*100000,b'ALBUM ARTIST=Past the cover')  # a block over 64 KB
assert t.album_artist('/mnt/mmc/a.flac')=='Chikoi The Maid'
assert t.album_artist('/mnt/mmc/a.flac',b'Stock')=='Stock'  # stock's ALBUMARTIST wins
assert t.album_artist('/mnt/mmc/b.flac')=='' and t.album_artist('/mnt/mmc/c.FLAC')=='x'*255
assert t.album_artist('/mnt/mmc/d.mp3')=='' and t.album_artist('/mnt/mmc/none.flac')==''
assert t.album_artist('/mnt/mmc/e.flac')=='Past the cover'
assert not t.handles  # every file closed
passed()
# An Ogg file whose comment header is over OGG_TAGS_MAX (4 MB; MusicBee's base64 pictures) is read by
# xiph.c, not stock's TagLib, which held it ~4 times over and got demo OOM-killed in a scan: each text
# field through stock's toolsFixId3ErrorCode, as libtag_c's (isLatin1, Latin-1, UTF-8) would reach it.

big=opus(b'TITLE=Born Dead Buried Alive',b'ARTIST=Hypocrisy','artist=ピーター'.encode(),b'ALBUM=The Arrival',b'GENRE='+b'x'*200,
         'COMPOSER=Peter Tägtgren'.encode(),b'ALBUMARTIST=Hypocrisy',b'DATE=2004',b'TRACKNUMBER=1/11',b'DISCNUMBER=2',
         b'MQAENCODER=MQAEncode',picture=4500000)
t=OggTagMachine({'/mnt/mmc/big.opus':big,'/mnt/mmc/cut.opus':big[:big.rfind(b'OggS',0,big.rfind(b'OggS'))],'/mnt/mmc/small.opus':opus(b'TITLE=Small',picture=100000),
                 '/mnt/mmc/flac.opus':flac(b'TITLE=no')})
for a in (0,1):
    info=t.info('/mnt/mmc/big.opus',a)
    assert t.stock_calls==0 and [t.text(info+o) for o in (0x280,0x100,0,0x200,0x480,0x580)]==['Born Dead Buried Alive',
        'Hypocrisy / ピーター','The Arrival','x'*127,'Peter Tägtgren','Hypocrisy']  # the genre through GENRE_COPY
    assert [t.get(info+o) for o in (0x680,0x684,0x688,0x68c,0x690)]==[2004,2,1,0x110 if a else 0x100,48000 if a else 0]  # disc, track
    assert [f[:2] for f in t.fixes]==[(k,k!=2) for k in range(1,7)] and t.fixes[1][2]==b'Hypocrisy / \xd4\xfc\xbf\xfc' and t.fixes[4][2:]==(b'Peter T\xe4gtgren','Peter Tägtgren'.encode())
info=t.info('/mnt/mmc/cut.opus',1)  # its last pages gone, the header never ends: TagLib's no tag, info untouched
assert t.stock_calls==0 and not t.fixes and t.u.mem_read(info,0x6a0)==bytes(0x6a0)
for path in ('/mnt/mmc/small.opus','/mnt/mmc/flac.opus','/mnt/mmc/none.opus'):  # under the cap, not Ogg, missing: stock's
    t.info(path); assert t.stock_calls==1 and not t.fixes,path
assert not t.handles; passed()
# Embedded art (toolsGetAlbumCover's entry, so Now Playing's, the Albums grids' and Coverflow's): an .ogg whose
# comment header is over OGG_TAGS_MAX gets none from stock (get_oggfile_albumpic parses TagLib's whole header),
# so the grid's fallback hands it to ffmpeg; one under the cap goes to stock, as an .opus does, never measured.
assert struct.unpack_from('<I',demo,fileoff(demo,HOOKS['toolsGetAlbumCover'][0]))[0]==j(payload_syms['ringnav_album_cover'])

t=OggCoverMachine({'/mnt/mmc/big.ogg':big,'/mnt/mmc/small.ogg':opus(b'TITLE=Small',picture=100000),'/mnt/mmc/big.opus':big})
assert t.cover('/mnt/mmc/big.ogg')==1 and not t.stock_covers and t.ffmpeg==1 and t.files[t.dst]==b'jpeg'
for path in ('/mnt/mmc/small.ogg','/mnt/mmc/big.opus'):
    assert t.cover(path)==1 and t.stock_covers==[path] and not t.ffmpeg,path
assert not t.handles; passed()
# A PNG that libpng refuses (cut short, damaged; a card too full to write one): stock's three libpng routines never
# test their _setjmp, so the error's longjmp starts the read or the write again, forever. Each call after a
# _setjmp goes through a guard (coverflow_art.c PNG_GUARD), which sends the error to one of stock's own endings.
from build import PNG_GUARDS
for call,_,guard,_,_ in PNG_GUARDS: assert struct.unpack_from('<I',demo,fileoff(demo,call))[0]==jal(payload_syms[guard])
names=lambda m: [c[0] for c in m.png]
F,P,I,GRAY=PngMachine.FILE,PngMachine.PNG,PngMachine.INFO,0x5cf74c
# The reader for an embedded PNG: no picture, the libpng structs and the file released.
assert PngMachine(False,'png_read_png').loops(); passed()
png=PngMachine(True,'png_read_png')
assert png.read()==0 and names(png)==['fopen','fread','png_sig_cmp','rewind','png_create_read_struct',
    'png_create_info_struct','_setjmp','png_init_io','png_read_png','png_destroy_read_struct','fclose'] and not png.live
assert png.png[7:10]==[('png_init_io',P,F),('png_read_png',P,I),('png_destroy_read_struct',P,I)]; passed()
# toolsGrayPngConvRgbPng, which every PNG cover file beside the music goes through: its header refused, as any
# cover's can be; a gray one's picture refused, after its rows were allocated; and the write of it as RGB.
for fail in ('png_read_info','png_read_image','png_write_info'): assert PngMachine(False,fail).loops(GRAY),fail
passed()
png=PngMachine(True,'png_read_info')
assert png.read(GRAY)==-1 and names(png)[6:]==['_setjmp','png_init_io','png_read_info','png_destroy_read_struct','fclose']
assert png.png[-2:]==[('png_destroy_read_struct',P,I),('fclose',F,png.png[-1][2])] and not png.live; passed()
png=PngMachine(True,'png_read_image')
assert png.read(GRAY)==-1 and names(png)[-11:]==['malloc','png_get_rowbytes','malloc','png_get_rowbytes','malloc','png_read_image',
    'free','free','free','png_destroy_read_struct','fclose']
assert names(png).count('fclose')==1 and not png.live; passed()
png=PngMachine(True,'png_write_info')
assert png.read(GRAY)==1 and names(png)[-6:]==['png_write_info','free','free','free','png_destroy_write_struct','fclose']
assert names(png).count('fclose')==2 and not png.live; passed()
# The crash log's scan record (tags.c crash_note): each tag read names its file in /tmp/q2-scan-file
# before stock reads it, and every 500th appends "<count> <VmRSS kB> <path>" to /tmp/q2-scan.log, which
# each demo starts afresh and stops past 64 KB.

t=ScanNoteMachine({'/mnt/mmc/a.flac':flac(b'ALBUM ARTIST=A'),'/tmp/q2-scan.log':bytearray(b'a past demo\n')})
assert t.album_artist('/mnt/mmc/a.flac')=='A' and t.seen==[b'/mnt/mmc/a.flac\n']  # named before stock reads it
assert t.files['/tmp/q2-scan-file']==b'/mnt/mmc/a.flac\n' and t.files['/tmp/q2-scan.log']==b'a past demo\n'
for i in range(2,500): t.album_artist(f'/mnt/mmc/{i}.opus')
assert t.files['/tmp/q2-scan-file']==b'/mnt/mmc/499.opus\n' and t.files['/tmp/q2-scan.log']==b'a past demo\n'
t.album_artist('/mnt/mmc/500.opus')
assert t.files['/tmp/q2-scan.log']==b'500 91000 /mnt/mmc/500.opus\n'  # this demo's first line starts the file
t.STATM=b'30000 23000 1200 1 0 25000 0\n'
for i in range(501,1001): t.album_artist(f'/mnt/mmc/{i}.opus')
assert t.files['/tmp/q2-scan.log']==b'500 91000 /mnt/mmc/500.opus\n1000 92000 /mnt/mmc/1000.opus\n'
long='/mnt/mmc/'+'x'*700  # a line holds 500 bytes of path at most
t.word(payload_syms['scan_counts'],1499); t.album_artist(long)
assert t.files['/tmp/q2-scan.log'].split(b'\n')[2]==b'1500 92000 '+long[:500].encode()
t.word(payload_syms['scan_counts']+4,65536); before=bytes(t.files['/tmp/q2-scan.log'])
t.word(payload_syms['scan_counts'],1999); t.album_artist('/mnt/mmc/2000.opus')
assert t.files['/tmp/q2-scan.log']==before and t.files['/tmp/q2-scan-file']==b'/mnt/mmc/2000.opus\n'  # capped
assert not t.fds and not t.handles; passed()
# Coverflow's shared folders (coverflow_art.c folders_shared, one sorted pass): exactly the old rule, an album
# shares when another album key has a track in its folder, the folder compared whole, so an FNV collision
# never shares.

assert fnv1a(b'/m/1062789')==fnv1a(b'/m/1279192')  # one folder hash, two folders
m=CoverflowMachine()
fixture=[('/m/Mix/a.mp3','A','X'),('/m/Mix/b.mp3','B','Y'),  # two albums in one folder
         ('/m/Purple/CD1/1.flac','Baroness','Purple'),('/m/Purple/CD1/2.flac','Baroness','Purple'),  # one album, one folder
         ('/m/Purple/Disc 2/1.flac','Baroness','Purple'),('/m/Other Purple/1.flac','STP','Purple'),  # disc folders; same name elsewhere
         (None,'C','Z'),('loose.mp3','D','Z'),('/top.mp3','E','W'),('/top2.mp3','E','W'),  # no path, no folder, the root's
         ('/m/Three/1.mp3','F','V'),('/m/Three/2.mp3','F','V'),('/m/Three/3.mp3','G','V'),  # two keys among three
         ('/m/1062789/a.mp3','H','U'),('/m/1279192/b.mp3','I','U')]  # colliding folders
recs=[]
for path,artist,album in fixture:
    r=m.song('t'); m.word(r+O['REC_PATH'],m.string(path) if path else 0)
    m.word(r+O['REC_ARTIST'],m.string(artist)); m.word(r+O['REC_ALBUM'],m.string(album)); recs.append(r)
def folder(p): return p[:p.rfind('/')] if p and '/' in p else None
old=[int(folder(p) is not None and any(folder(q)==folder(p) and (a2,b2)!=(a,b) for q,a2,b2 in fixture)) for p,a,b in fixture]
assert old==[1,1,0,0,0,0,0,0,0,0,1,1,1,0,0]
marks=m.call(address=payload_syms['folders_shared'],args=(m.deque(recs),len(recs),0,0),gap=0)
assert list(m.u.mem_read(marks,len(recs)))==old
assert m.call(address=payload_syms['folders_shared'],args=(m.deque([]),0,0,0),gap=0); passed()  # no albums: no marks, not a failure
# Boot reads it too (ringnav_bootmode), so Tags & Sorting shows it before any Library page has opened.
for config,text in (({},'Artists: Album Artist'),({'ARTISTTYPE':'0'},'Artists: Artist')):
    shown=settings_page('display','scroll_view_display',config,boot=True,sub=DISPLAY_TAGS)[2]
    assert shown()[0]==text,config
passed()
# Mono Audio (crossfade.c mono_click): saved as Q2POD MONO, the row's text following, and the int
# hciplayer and q2video map (MONO_FILE) set live. No file until it is first turned on.

m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_CHANNELS,cls=MonoMachine)
assert not [c for c in m.calls if c[0]=='mono:open']
for mode in (1,2,3,0):
    assert click(0)==[(mode,'Q2POD','MONO')] and texts()[0]=='Mono Audio' and m.get(m.flag)==mode
assert [c[0] for c in m.calls if c[0]=='mono:open']==[]; passed()  # mapped once
# A failed map must never publish an inode that consumers could retain forever.

m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_CHANNELS,cls=FailedMapMachine)
assert click(0)==[(1,'Q2POD','MONO')]
assert 'mono:mmap' in [c[0] for c in m.calls] and 'mono:rename' not in [c[0] for c in m.calls]
passed()
