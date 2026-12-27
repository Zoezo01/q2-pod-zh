"""Games, Internet Radio, stock's shell commands, Streaming's slots and pages of a card app's menu."""
from q2emu import *

# Games (patch/games.c, iPod): the Library's Games row shows while the card has a card game, and opens the chooser of
# those games by name; Home's Shortcut at Games opens the same chooser. Return in the chooser goes back to the Library.
CONFIG['SHORTCUT']='6'; m=CardMachine({},{}); del CONFIG['SHORTCUT']
card_app(m,'blocks','name=Blocks\ngame=1\n')
def games_open():
    view=m.node('scroll_view','scroll_view_localmusic',[m.node('list_item') for _ in range(11)]); m.top=m.node('window','localmusic_page',[view])
    assert m.call(address=HOOKS['localmusic_page_init'][0],args=(m.top,5,0,0),gap=0,count=5_000_000)==0
    button=m.nodes[m.nodes[view]['children'][-2]]['children'][0]; icon,label,into=m.nodes[button]['children']
    assert m.nodes[icon]['image']=='local_games' and m.nodes[label]['text']=='Games'
    library_geometry(m,m.nodes[view]['children'][-2])
    f,ctx=m.handler(button,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000)==0
    m.page=m.top; assert m.nodes[m.page]['name']=='games_page' and m.nodes[m.page]['style:normal:bg_color']==-0x1000000
    return m.nodes[m.page]['children']
assert m.text(m.call(address=payload_syms['ipod_home_shortcut'],args=(0,0,0,0),gap=0))=='Games'
assert m.call(address=payload_syms['home_shortcut_open'],args=(0,m.event,0,0),gap=0,count=5_000_000)==0
m.page=m.top; assert m.nodes[m.page]['name']=='games_page'
m.close()
chooser,=games_open()
assert labels(m,chooser)==['Games','Blocks']
def paint(): m.call(address=HOOKS['widget_on_paint_border'][0],args=(chooser,m.canvas,0,0),gap=0,clear=False,count=50_000_000)
paint(); assert m.key()==11; passed()  # Return in the chooser goes back to the Library
m.close(); assert m.get(payload_syms['g'])==0; passed()

# The reentrant clock import resolves tzset's lazy GOT slot once (no shared buffer written), then
# calls localtime_r with the caller's buffer, preserving both arguments and the return address.
from build import run
clock_got=next(int(w[0],16) for line in run('readelf','-AW',B/'stock-demo').splitlines()
               if len(w:=line.split())>=6 and 'UND' in w and w[-1].split('@')[0]=='tzset')
class ClockImportMachine(Machine):
    def hook(self,u,address,size,unused):
        if self.handlers.get(address)=='tzset@GLIBC_2.0':
            self.word(clock_got,syms['tzset@GLIBC_2.0']+4+7724)  # loader's resolved tzset
        super().hook(u,address,size,unused)
m=ClockImportMachine(); del m.handlers[payload_syms['peq_lib_localtime_r']]
m.handlers[syms['tzset@GLIBC_2.0']+4]='localtime_r'
now=m.alloc(4); buf=m.alloc(44); m.word(now,m.wall[1])
assert m.call(address=payload_syms['peq_lib_localtime_r'],args=(now,buf,0,0),gap=0)==buf
assert m.get(buf+8)==18 and m.get(buf+4)==14
m.word(clock_got,0); m.clock=(7,30)
assert m.call(address=payload_syms['peq_lib_localtime_r'],args=(now,buf,0,0),gap=0)==buf
assert m.get(buf+8)==7 and m.get(buf+4)==30; passed()

# Every saved timezone index applies its TZ; stock's indices keep their city.
zones=TimezoneMachine()
assert TIMEZONES[22]==('GMT+8 Shanghai','Asia/Shanghai') and TIMEZONES[6][1]=='CST6' and TIMEZONES[27][1]=='Pacific/Marquesas'
for index, (_, name) in enumerate(TIMEZONES):
    zones.byte(syms['g_time_zone'],index)
    zones.call(address=HOOKS['select_timezone'][0],args=(0,0,0,0),gap=0)
    assert [zones.text(c[1]) for c in zones.calls if c[0]=='toolsSetTimeZone']==[name]
    assert len([c for c in zones.calls if c[0]=='tzset@GLIBC_2.0'])==1
passed()
# autotime_page's zone rows show the offset each zone has now and run west to east by it, ties in
# TIMEZONE_ORDER; each is built, ticked and named (image_choice) by its saved index, then the saved
# zone is set again. Here New York and Halifax are on daylight saving. A label too long for the row keeps its ellipsis rather than scrolling once.
assert [timezone_offset(TIMEZONES[i][0]) for i in TIMEZONE_ORDER]==sorted(timezone_offset(l) for l,_ in TIMEZONES)
zones=ZoneRowMachine(); zones.tz=None
zones.mock('image_create','hscroll_label_create','widget_use_style','widget_set_name','toolsSetTimeZone',
           'image_set_draw_type','image_base_set_image','set_hscroll_label_attribute','widget_set_tr_text','widget_on','tk_snprintf')
zone_now={i:timezone_offset(l)+60*(z in SUMMER) for i,(l,z) in enumerate(TIMEZONES)}
zone_rows=sorted(TIMEZONE_ORDER,key=lambda i:zone_now[i])
def zone_label(i):
    m=abs(zone_now[i]); return f"GMT{'-' if zone_now[i]<0 else '+'}{m//60}{f':{m%60:02d}' if m%60 else ''} {TIMEZONES[i][0].split(' ',1)[1]}"
saved=zone_rows[5]; zones.byte(syms['g_time_zone'],saved)
for row in range(1,len(TIMEZONES)+1):
    item=zones.node('list_item'); zones.calls=[]; zones.call(address=HOOKS['timezone_row'][0],args=(item,row,0,0),gap=0)
    if row==1:
        assert len([c for c in zones.calls if c[0]=='tzset@GLIBC_2.0'])==len(TIMEZONES)+1
        assert [zones.text(c[1]) for c in zones.calls if c[0]=='toolsSetTimeZone']==[z for _,z in TIMEZONES]+[TIMEZONES[saved][1]]
    index=zone_rows[row-1]; button,=zones.nodes[item]['children']; label,image=zones.nodes[button]['children']
    assert zones.nodes[button]['name']==str(index+1)  # the click handler's atoi, less one, is the saved index
    assert zones.nodes[label]['text']==zone_label(index) and zones.nodes[label]['hscroll_label_set_only_focus']==1
    assert zones.nodes[image]['name']==f'image_choice{index}' and zones.nodes[image]['image']==('select' if index==saved else 'unselect')
zone_labels=[zone_label(i) for i in zone_rows]
assert zone_labels.index('GMT-4 New York')<zone_labels.index("GMT-3:30 St. John's")<zone_labels.index('GMT-3 Halifax')<zone_labels.index('GMT-3 Buenos Aires')
assert 'GMT-5 Chicago' not in zone_labels and 'GMT-6 Chicago' in zone_labels
passed()
# Stock's caption, in the row-high item between row 0 and row 1, sits at y 20 of it, over row 1: under Classic it fills its item, in the theme's face. No caption (Automatic off): row 0 stays as it is.
def zone_caption(light,text=1):
    z=classic_light_on(classic_light_new(ZoneRowMachine)) if light else ZoneRowMachine()
    z.mock('image_create','hscroll_label_create','widget_use_style','widget_set_name','toolsSetTimeZone','image_set_draw_type','image_base_set_image','set_hscroll_label_attribute','widget_set_tr_text','widget_on','tk_snprintf')
    cap=z.node('hscroll_label','',text='Time Zone Selection') if text else z.node('button','0'); first=z.node('list_item'); capitem=z.node('list_item','',[cap]); item=z.node('list_item')
    sv=z.node('scroll_view','scroll_view',[first,capitem,item]); parents(z,sv); place(z,cap,0,20,375,20)
    z.call(address=HOOKS['timezone_row'][0],args=(item,1,0,0),gap=0); return z,cap
z,zc=zone_caption(1); assert wbox(z,zc)==(0,0,375,32) and z.nodes[zc]['style:normal:font_name']=='classic-light' and z.nodes[zc]['style:normal:font_size']==17
z,zc=zone_caption(1,0); assert wbox(z,zc)==(0,20,375,20)
z,zc=zone_caption(0); assert wbox(z,zc)==(0,20,375,20); passed()
# Streaming's rows after stock's: Tidal Downloads (the card's cached Tidal tracks) and AirPlay (its switch's page).
m=SpotMachine({}); stream_page(m); passed()
def start():  # mclStartPlayer's hook with m, the calls it made
    m.calls=[]; m.sent=[]; m.call(address=HOOKS['mclStartPlayer'][0],args=(0,0,0,0),gap=0,clear=False,count=5_000_000)
    return [c[0] for c in m.calls]
# The station player (patch/station.c, docs/internals.md#station-player): a source app's station list (URL mode,
# addon.c stream_poll) played by q2video -r, its tags from STATION_STATE, on the sources' Now Playing.
RSTATE,RSOCK='/tmp/q2station.state','/tmp/q2station.sock'
# A station: local music stops, then q2video -r on the headphone DAC's PCM with the URL as plain argv, Now Playing
# under the app's name. The page says it connects.
m=NetMachine(); m.top=m.node('window','home_page'); home=m.top
m.play=2; m.forked=0; stations(m)  # local music playing, the child execs and never returns
names=[c[0] for c in m.calls]; assert names.index('player_stop')<names.index('config_outputchannel')<names.index('mclSetMute')<names.index('fork')
assert m.execs==[('/usr/bin/q2video','/usr/bin/q2video','-r','plughw:0,0',('https://three/c?x=1',0))]
m.play=1; m.forked=4343; assert stations(m)==1; np=m.top; assert m.nodes[np]['name']=='sourcenp_page'
m.advance(500); assert m.labels(np)==['Tuner','Three','','','Connecting…','','','Nothing playing']
# The heart, at local Now Playing's place, empty: the app's favourites are its own to know.
heart=next(w for w in m.nodes[np]['children'] if m.nodes[w].get('image') in ('play_fav','play_unfav'))
heart_y=O['NP_ART_TOP']+O['SPOT_ART_PX']-50+O['NP_ICON_PAD']
from ipod import NP_ICONS_END, NP_ICON
heart_x=NP_ICONS_END-NP_ICON
assert m.nodes[heart]['image']=='play_unfav' and [m.get(heart+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[heart_x,heart_y,50,50]; passed()
# Classic (stream_ipod): the local page's places: the placeholder in the slanted art's box, the station, artist and song
# in the title's, artist's and album's rows, the stream in "3 of 12"'s, the heart at local Now Playing's, the running
# time left of the page's bar; the app's name in the bar.
CONFIG.clear(); CONFIG.update(THEME='1',LIGHT='0')
A,bx,by=O['NP_IPOD_ART'],O['NP_IPOD_BAR_X'],O['NP_IPOD_BAR_Y']; R=(A*O['SLANT_REFLECT_PCT']+99)//100; TO=(O['NP_IPOD_TIME_H']-O['NP_BAR_IPOD']+1)//2  # the times' box above the bar
GAP,W1=O['NP_IPOD_TIME_GAP'],O['NP_IPOD_TIME_W1']; edge=bx-GAP-W1
r=NetMachine(); r.top=r.node('window','home_page'); r.forked=4343; assert stations(r,STATIONS.replace(b'start=1',b'start=0'))==1
rnp=r.top; assert r.nodes[rnp]['name']=='sourcenp_page'; r.advance(500)
rinfo=r.nodes[rnp]['children'][0]  # the page's track view
rart=next(w for w in r.nodes[rinfo]['children'] if r.nodes[w]['type']=='image' and r.nodes[w].get('image')=='default_album_flow')  # PLACEHOLDER
assert wbox(r,rart)==(O['SPOT_ART_X'],O['NP_IPOD_ART_Y'],A,A+R)
rl={r.nodes[w].get('text'):w for w in r.nodes[rinfo]['children'] if r.nodes[w]['type']=='hscroll_label'}
assert wbox(r,rl['One'])==(O['NP_IPOD_TEXT_X'],O['NP_IPOD_TEXT_Y'],375-16-O['NP_IPOD_TEXT_X'],28) and r.nodes[rl['Tuner']]['visible']==0
assert wbox(r,rl['Connecting…'])==(O['NP_IPOD_TEXT_X'],O['NP_IPOD_TEXT_Y']+90,375-16-O['NP_IPOD_TEXT_X'],20) and r.nodes[rl['Connecting…']]['style:normal:font_size']==16
rheart=next(w for w in r.nodes[rnp]['children'] if r.nodes[w].get('image') in ('play_fav','play_unfav'))
assert wbox(r,rheart)==(O['NP_IPOD_FAV_X'],O['NP_IPOD_FAV_Y'],50,50) and r.nodes[rheart]['image']=='play_unfav'
# the running time in "-59:59"'s box until the hour (ipod_times), the bar between it and its mirror
W2=O['NP_IPOD_TIME_W2']; bx,bw=edge+W2+GAP,375-2*(edge+W2+GAP)
relapsed=next(w for w in r.nodes[rinfo]['children'] if r.nodes[w]['type']=='hscroll_label' and wbox(r,w)[0]==edge)
assert wbox(r,relapsed)==(edge,by-TO,W2,O['NP_IPOD_TIME_H']) and r.nodes[relapsed]['style:normal:font_size']==O['NP_IPOD_TIME_PX']
rbar=next(w for w in r.nodes[rinfo]['children'] if r.nodes[w]['type']=='view' and wbox(r,w)[0]==bx)
assert wbox(r,rbar)==(bx,by,bw,O['NP_BAR_IPOD']+O['SCRUB_REFLECT_ROWS']) and bw==227
r.destroy(rnp); passed()
CONFIG.clear()
# Playing: its tags (the StreamTitle as artist - title), the stream and the time since the sound
# started; standby and auto power-off held (not the screen's timer) and the DAC kept on.
m.word(syms['g_dacoff_time'],5)
m.files[RSTATE]=bytearray(f'state=playing\ntitle=Some Artist - A Song\ncodec=MP3\nbitrate=128\nat={m.now}\n'.encode())
m.poll(); assert ('reset_poweroptions_timer',1,1,0) in [c[:4] for c in m.calls] and m.get(syms['g_dacoff_time'])==0
m.advance(3000); assert m.labels(np)==['Tuner','Three','Some Artist','A Song','MP3 128 kbps','0:03','','Nothing playing']
# The volume reaches q2video for Bluetooth's and USB's soft volume, once a change.
m.byte(syms['g_volume'],44); m.poll(); assert m.sent==[(m.sent[0][0],'v,',2,0x40,1,RSOCK,110)]; m.poll(); assert not m.sent; passed()
# The heart: a tap is a line in the app's fav.log, the station's URL as a URL queue's item, and the heart flips;
# again, and the line says it no longer is.
FAVLOG='/mnt/mmc/.tuner/fav.log'
f,ctx=m.handler(heart,O['EVT_CLICK']); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000)==0
m.advance(500); assert m.files[FAVLOG]==b'\nitem\t1\thttps://three/c?x=1\n' and m.nodes[heart]['image']=='play_fav'
m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000); m.advance(500)
assert m.files[FAVLOG]==b'\nitem\t1\thttps://three/c?x=1\n\nitem\t0\thttps://three/c?x=1\n' and m.nodes[heart]['image']=='play_unfav'
assert '/mnt/mmc/Radio/favourites.m3u' not in m.files and not m.toasts; passed()
# Play/Pause stops it (q, then its end) and starts it again; the side buttons step through the
# app's list, round the ends; on any page.
def forks(): return [c[0] for c in m.calls].count('fork')
def station(): m.advance(500); return m.labels(np)[1]
m.top=home; m.waited=4343
assert m.key(O['KEY_PLAY'])==11 and m.sent[0][1]=='q' and RSTATE not in m.files and not forks()
assert m.key(O['KEY_PLAY'])==11 and forks()==1 and station()=='Three'
assert m.key(O['KEY_FWD_BTN'])==11 and m.sent[0][1]=='q' and forks()==1 and station()=='http://two/b'
assert m.key(O['KEY_FWD_BTN'])==11 and station()=='One'
assert m.key(O['KEY_BACK_BTN'])==11 and station()=='http://two/b'; passed()
# Media keys reach the station even with local Now Playing visible.
m.top=m.node('window','playing_page')
assert m.key(O['KEY_FWD_BTN'])==11 and forks()==1
m.top=home; passed()
# Local music starting takes the output: q2video quits first, and the keys are local music's again.
names=start(); assert m.sent[0][1]=='q' and names.index('waitpid')<names.index('stock_start_player')
assert m.key(O['KEY_PLAY'])!=11 and not forks(); passed()
# A q2video that does not quit within STATION_QUIT_MS is killed.
assert stations(m)==1; m.waited=0; m.top=home
m.handlers[syms['waitpid@GLIBC_2.0']]='s:waitpid'  # WNOHANG polls say running; the blocking wait reaps
m.record_syscalls(); t0=m.now; assert m.key(O['KEY_PLAY'])==11 and 1500<=m.now-t0<=1540 and m.syscalls[-1][:3]==(4037,m.forked,9)  # kill(2)
m.handlers[syms['waitpid@GLIBC_2.0']]='b:waitpid@GLIBC_2.0'; passed()
# One that gives up says so.
assert m.key(O['KEY_PLAY'])==11; m.files[RSTATE]=bytearray(b'state=error\n'); m.waited=4343; m.poll()
m.advance(500); assert m.labels(np)[4]=="Can't play this station" and 'reset_poweroptions_timer' not in [c[0] for c in m.calls]
# Its ALSA reason, when it had no device, is shown.
assert m.key(O['KEY_PLAY'])==11; m.files[RSTATE]=bytearray(b'state=error\nerror=open: Device or resource busy\n'); m.waited=4343; m.poll()
m.advance(500); assert m.labels(np)[4]=="Can't play: open: Device or resource busy"; passed()
# Download Cover & Lyrics' lyrics (onlinematch.c ringnav_lyric_search, at kugou_obtainlyric's entry): LRCLIB
# alone. keyinfo's title and artist are searched; the first result with synced lyrics goes to out with a BOM,
# less its opening credits. None found, the names without accents are searched, if that changes them; a busy
# reply is asked again, three requests in all. Found or not, it returns 1, so online_lyricthd skips NetEase,
# and Kugou's own search (past the entry's jump) never runs. demo's cJSON is stood in for by Python's json.
m=LyricSearchMachine()
found=json.dumps([{'syncedLyrics':None,'plainLyrics':'x'},{'syncedLyrics':'[00:00.00] Lyrics : A\n[00:12.00]Look at the stars'},
                  {'syncedLyrics':'[00:01.00]Second'}]).encode()
stars='﻿[00:12.00]Look at the stars'.encode()  # the first synced result, its credit cut
LRCLIB='https://lrclib.net/api/search?track_name=%s&artist_name=%s'
busy=b'{"message":"The server is busy, please retry in a moment","name":"ServerOverloaded","statusCode":503}'
def kugou(): return 'kugou' in [c[0] for c in m.calls]
assert m.search('Yellow','Coldplay',found)==1 and m.urls==[LRCLIB%('Yellow','Coldplay')] and m.written=={'/tmp/oslyric_7':stars}
assert m.search('Yellow','Coldplay',b'[]')==1 and len(m.urls)==1 and not m.written and not kugou()  # nothing to fold
# Hataałii: none under its own name, so its folded one, Hataalii; an instrumental counts as none.
plain=LRCLIB%('Rains%20Over%20Dzil','Hataalii')
assert m.search('Rains Over Dził','Hataałii',b'[]',found)==1 and m.urls[1:]==[plain] and m.written=={'/tmp/oslyric_7':stars}
assert m.urls[0]==LRCLIB%('Rains%20Over%20Dzi%C5%82','Hataa%C5%82ii')
for none in (b'[]',json.dumps([{'syncedLyrics':None,'instrumental':True}]).encode()):
    assert m.search('Rains Over Dził','Hataałii',none,none)==1 and len(m.urls)==2 and not m.written and not kugou()
# Busy: asked again, three requests at most, the fold only after an answer; offline: one request.
assert m.search('Yellow','Coldplay',busy,found)==1 and len(m.urls)==2 and m.written=={'/tmp/oslyric_7':stars}
assert m.search('Rains Over Dził','Hataałii',b'[]',busy,b'[]',found)==1 and m.urls[1::2]==[plain,plain] and m.written
assert m.search('Yellow','Coldplay',busy,busy,busy,found)==1 and len(m.urls)==3 and not m.written and not kugou()
assert m.search('Yellow','Coldplay',found,code=0)==1 and len(m.urls)==1 and not m.written and not kugou()
assert m.search('','Coldplay',found)==1 and not m.written and not m.urls; passed()  # no title: no request

# Its accept (onlinematch.c ringnav_lyric_save, at LYRIC_SAVE_CALL): stock's snprintf of cp -rf /tmp/oslyric_N
# "/mnt/mmc/.downpic/<name>" for system() becomes a copy beside the song, through .part, as Download Album Lyrics
# saves, the .downpic copy stock's loader would show first goes, and system() gets ":". The song is the queue's
# whose file name stock turns into name. Not in the queue, a CUE track's, or a card that can't be written there: the
# copy goes to stock's .downpic/<name> instead, never stock's command, whose name the shell would run (GHSA-qp92-mq7c-6r64).
from build import LYRIC_SAVE_CALL
assert m.text(0x78b510)=='cp -rf %s "/mnt/mmc/.downpic/%s"' and m.get(LYRIC_SAVE_CALL)==jal(payload_syms['ringnav_lyric_save'])
m=lyric_save(); assert m.save('01 Yellow.lrc')==':' and m.files['/mnt/mmc/Coldplay/01 Yellow.lrc']==LRC
assert m.unlinked==['/mnt/mmc/.downpic/01 Yellow.lrc'] and '/mnt/mmc/.downpic/01 Yellow.lrc' not in m.files
assert not [p for p in m.files if p.endswith('.part')]; passed()
m=lyric_save(); assert m.save('02 Other.lrc')==':' and m.files['/mnt/mmc/.downpic/02 Other.lrc']==LRC and not m.unlinked; passed()  # not in the queue
m=lyric_save(); assert m.save('x$(touch p)`id`".lrc')==':' and m.files['/mnt/mmc/.downpic/x$(touch p)`id`".lrc']==LRC; passed()
m=lyric_save(); assert m.save('../../x.lrc')==':' and set(m.files)=={'/tmp/oslyric_7','/mnt/mmc/.downpic/01 Yellow.lrc'}; passed()  # a '/' leaves .downpic
m=lyric_save(REC_CUE_END=90); assert m.save('01 Yellow.lrc')==':' and '/mnt/mmc/Coldplay/01 Yellow.lrc' not in m.files
assert m.files['/mnt/mmc/.downpic/01 Yellow.lrc']==LRC; passed()
m=lyric_save(); m.fail_write=True; assert m.save('01 Yellow.lrc')==':' and m.files['/mnt/mmc/.downpic/01 Yellow.lrc']==b'[00:00.00]Kugou'; passed()  # can't write the card
# No lyrics chosen there (ringnav_lyric_drop, at LYRIC_DROP_CALL): stock's snprintf of rm -rf "/mnt/mmc/.downpic/<name>"
# for the same system() becomes an unlink of that copy, and system() gets ":" again, whatever the name holds.
from build import LYRIC_DROP_CALL
assert m.text(0x78b534)=='rm -rf "/mnt/mmc/.downpic/%s"' and m.get(LYRIC_DROP_CALL)==jal(payload_syms['ringnav_lyric_drop'])
m=lyric_save(); assert lyric_drop(m,'01 Yellow.lrc')==':' and m.unlinked==['/mnt/mmc/.downpic/01 Yellow.lrc']; passed()
m=lyric_save(); assert lyric_drop(m,'x$(touch p)`id`".lrc')==':' and m.unlinked==['/mnt/mmc/.downpic/x$(touch p)`id`".lrc']; passed()
m=lyric_save(); assert lyric_drop(m,'../../x.lrc')==':' and lyric_drop(m,'y'*0x201)==':' and not m.unlinked  # a '/', or too long
assert lyric_drop(m,'y'*0x200)==':' and m.unlinked==['/mnt/mmc/.downpic/'+'y'*0x200]; passed()  # the longest that fits
# USB storage's end mounts the card as the mdev script does (build.py CARD_MOUNT_FMT): q2mount's line in stock's ntfs-3g
# line's 20 bytes, its tail still the TF card update's folder (0x78be04), and stock's plain mount after it for when
# q2mount fails.
from build import CARD_MOUNT_FMT, CARD_MOUNT_REF
assert m.text(CARD_MOUNT_FMT)=='q2mount %s /mnt/mmc' and m.text(0x78be04)=='mnt/mmc' and m.text(CARD_MOUNT_FMT+20)=='mount %s /mnt/mmc'
assert m.get(CARD_MOUNT_REF[0])==CARD_MOUNT_REF[1]; passed()
# Now Playing's cover thread showing that pick (ringnav_cover_copy, at COVER_PICK_CALL): stock's snprintf of
# cp -f "/mnt/mmc/.downpic/<file name>.jpg" '/tmp/externpic.jpg' for system() becomes the copy, through .part.
from build import COVER_PICK_CALL
assert m.text(0x786954)=='cp -f "%s" \'%s\'' and m.get(COVER_PICK_CALL)==jal(payload_syms['ringnav_cover_copy'])
src='/mnt/mmc/.downpic/x$(touch p)`id`.flac.jpg'
m=LyricSaveMachine({src:LRC}); assert cover_copy(m,src)==':' and m.files=={src:LRC,'/tmp/externpic.jpg':LRC}; passed()
m=LyricSaveMachine({}); assert cover_copy(m,src)==':' and not m.files; passed()  # gone since stock's access()
# The lyrics loader's and the thumbnailers' cp snprintfs (COPY_CALLS) become the same copy (a long one's case is last).
from build import COPY_CALLS
assert m.text(0x78fb5c)=='cp "%s" %s' and m.text(0x7906ac)=='cp "%s" "%s"'
assert all(m.get(call)==jal(payload_syms['ringnav_cover_copy']) for call,_ in COPY_CALLS)
# A folder's delete (folder_delete.c ringnav_folder_rm, at FOLDER_RM_CALL): remove_file's rm -rf "<folder>" puts the
# path in single quotes instead, so the shell expands nothing in it; test/fw runs the command through /bin/sh.
from build import FOLDER_RM_CALL
assert m.text(0x787cd8)=='rm -rf "%s"' and m.get(FOLDER_RM_CALL)==jal(payload_syms['ringnav_folder_rm'])
from build import LOCK_DARK_CALL
assert m.get(LOCK_DARK_CALL[0])==jal(payload_syms['lockscreen_dark']); passed()  # screen off: black under the next lock screen
cmd=m.alloc(0x61b); m.call(address=payload_syms['ringnav_folder_rm'],args=(cmd,0x61b,0x787cd8,m.string("/mnt/mmc/$NOT/Guns N' Roses")),gap=0)
assert m.text(cmd)=="rm -rf '/mnt/mmc/$NOT/Guns N'\\'' Roses'"; passed()
# A playlist's, a .lrc's and a .cue's conversions (playlists.c ringnav_iconv_cmd_0x400, _0x600 and _0x200, at
# ICONV_CMD_CALLS) single-quote the path; test/fw runs the command through /bin/sh.
from build import ICONV_CMD_CALLS
assert m.text(0x78a0cc)=='iconv -f gb18030 -t utf-8 "%s" > %s' and m.text(0x78a7c4)=='/tmp/templyric' and m.text(0x791294)=='/tmp/tempcue.cue' and m.text(0x7913cc)=='/tmp/tmploadm3u.txt'
assert all(m.get(call)==jal(payload_syms[entry]) for entry,call,*_ in ICONV_CMD_CALLS)

# Streaming: the card apps after stock's rows, by name, each with its icon and no name (stock's row
# click never sees it); a folder without its binary or its manifest, or an id that can't be one (it
# goes into shell commands), is no app.
m=AppMachine(); card_app(m,'filebrowser','name=File Browser\nqr=1\n'); card_app(m,'deezer','name=Deezer\n')
card_app(m,'gone','name=Gone\n'); m.files.pop('/mnt/mmc/.gone/q2-gone'); card_app(m,'Bad_Id','name=Bad\n')
m.tree['/mnt/mmc']+=[('Music',4)]
# Its own icon when it ships one: the rows' 40 px, else the 52 px one (addon_scan reads each one's size).
for f in ('/mnt/mmc/.deezer/icon.png','/mnt/mmc/.deezer/icon-40.png','/mnt/mmc/.soulseek/icon.png'): m.files[f]=bytearray(png_head(40,40))
rows=stream_rows(m)
assert list(rows)==['Deezer','File Browser','Soulseek','Tidal Downloads','AirPlay','Configuration'],list(rows)
icons={'Deezer':'file:///mnt/mmc/.deezer/icon-40.png',
       'Soulseek':'file:///mnt/mmc/.soulseek/icon.png','File Browser':'stream_app'}
for t,want in icons.items():
    icon=m.nodes[rows[t]]['children'][0]; assert m.nodes[icon]['image']==want and not m.nodes[rows[t]].get('name'),(t,m.nodes[icon]['image'])
passed()
# Capabilities (addon.c addon_scan, docs/internals.md): every Streaming scan writes /tmp/q2-addon.caps, the
# card-app features this firmware has as words on one line, a set; a stale file is written over.
CAPS='/tmp/q2-addon.caps'
m=AppMachine(); stream_rows(m); caps=bytes(m.files[CAPS])
assert caps.endswith(b'\n') and caps.count(b'\n')==1,caps
assert set(caps.split())=={b'playlist',b'progress',b'pages',b'library',b'goto',b'sleep',b'game',b'audio',b'sections',b'art',b'window',b'urls',b'sort',b'field',b'more',b'fav',b'now',b'fieldtext',b'wake',b'audio2',b'dim',b'gameview',b'eq',b'screen',b'volume',b'wifi',b'network',b'bar',b'switch',b'playkept',b'playing',b'takeover',b'player',b'input',b'needs',b'bt',b'seen',b'secrets',b'places',b'wifiplay',b'wifihold',b'source',b'nowplaying',b'covers',b'cjkcustom',b'coverat',b'options',b'playernow',b'typing',b'dsp'},caps
m.files[CAPS]=bytearray(b'stale\n'); stream_rows(m); assert m.files[CAPS]==caps; passed()
# Classic, Home's Split: the Streaming row slides Streaming's rows in, as the Library's: the page's own constructor fills the
# list, what it sets on a window goes again, every row (stock's 70 px Tidal row and the added ones) takes Home's width and height,
# its icon hidden, and Return slides back. The pane follows the row: the fixed services' 96 px copies, a card app's file scaled to
# them, its name under it. Home's Full and Carousel keep stock's page.
CONFIG['TIMETITLE']='1'; m=split_stream(); del CONFIG['TIMETITLE']
card_app(m,'deezer','name=A long name for a card app here\n'); m.files['/mnt/mmc/.deezer/icon.png']=bytearray(png_head(52,52))
lst,sets,slist=[named(m,m.top,n) for n in ('list_view_home','list_view_homeset','list_view_homestream')]; sview=named(m,m.top,'scroll_view_streamsset'); art=named(m,m.top,'img_homeart')
assert not m.nodes[slist]['visible'] and m.nodes[slist]['sensitive']==0
ltitle=m.node('hscroll_label','label_title'); lbar=classic_light_bar(m,ltitle)
stock_tidal(m,sview); m.calls=[]; m.image_loads=[]; assert stream_open(m)==0
assert next(c for c in m.calls if c[0]=='stock_stream')[1]==slist and next(c for c in m.calls if c[0]=='stream_bg')[1]==slist
assert next(c for c in m.calls if c[0]=='widget_off_by_ctx')[1:3]==(slist,slist) and next(c for c in m.calls if c[0]=='widget_layout')[1]==slist
assert m.nodes[slist]['visible'] and m.nodes[slist]['sensitive']==1 and not m.nodes[lst]['visible'] and m.nodes[art]['visible'] and m.nodes[slist]['animated']=='x'
assert ltitled(m,lbar,ltitle)=='Streaming'
srows=m.nodes[sview]['children']; names=[]
for r in srows:
    b=m.nodes[r]['children'][0]; assert [m.get(b+O[o]) for o in ('W_X','W_Y','W_W','W_H')]==[0,0,O['HOME_SPLIT_W'],32],b
    ll=[c for c in m.nodes[b]['children'] if m.nodes[c]['type']=='hscroll_label'][0]; names.append(m.nodes[ll]['text'])
    assert [m.get(ll+O[o]) for o in ('W_X','W_Y','W_W','W_H')]==[20,0,147,32],(names[-1],[m.get(ll+O[o]) for o in ('W_X','W_Y','W_W','W_H')])  # the row holds the 27 px font: AWTK draws nothing in a shorter box
    assert not m.nodes[m.nodes[b]['children'][0]]['visible'],names[-1]  # the icon; a list_into stays, stock's is empty
assert names==['TIDAL','A long name for a card app here','Soulseek','Tidal Downloads','AirPlay','Configuration'],names
want=['classic_light_stream_tidal','file:///mnt/mmc/.deezer/icon.png','classic_light_stream_app','classic_light_stream_tidal','classic_light_stream_airplay','classic_light_stream_config']
assert m.image_loads[:5]==[w for w in want if not w.startswith('file:')],m.image_loads  # the build's decoded here, not on the wheel's path; a card app's file waits for the pane
passed()
# The pane on each row, by the wheel: 96 px at 46, 62 of the pane, whatever the icon's size; the name, cut to the pane's count_w.
m.art_size=(40,40); m.paint(sview); m.advance(10); m.paint(sview)
PANE=(46,62,96,96)
for i,(icon,text) in enumerate(zip(want,['TIDAL','A long name for a card app here','Soulseek','Tidal Downloads','AirPlay','Configuration'])):
    if i:
        m.calls=[]; assert m.call()==11
        assert not [c[0] for c in m.calls if c[0] in ('opendir@GLIBC_2.0','fopen@GLIBC_2.2','toolsReadConfig')],i  # the wheel's path reads nothing
    cost=[0]; hook=m.u.hook_add(UC_HOOK_CODE,lambda *a: cost.__setitem__(0,cost[0]+1),begin=BASE,end=SCRATCH-1); loaded,draws,caption=stream_shows(m); m.u.hook_del(hook)
    if icon.startswith('file:'):  # the bilinear, again at each step of a wheel back and forth over card apps: its cost pinned
        assert cost[0]<2_000_000,cost  # 1,486,241 measured: a 2x regression fails, a small change doesn't
    assert loaded==[icon],(i,loaded); assert draws==[((0,0,96,96) if icon.startswith('file:') else (0,0,40,40),PANE)],(i,draws)
    if icon.startswith('file:'):  # a card app's, bilinear once, to a 96 px frame: the next paint only draws it; a pixel's four neighbours, weighted by alpha
        frames=[f for f in m.frames if m.get(f)==96]; assert len(frames)==1 and m.u.mem_read(frames[0]+0xe,2)==b'\x01\x00'
        assert [c for c in m.calls if c[0]=='widget_unload_image' and c[1]==art]  # the file's bitmap leaves the cache once scaled
        cost=[0]; hook=m.u.hook_add(UC_HOOK_CODE,lambda *a: cost.__setitem__(0,cost[0]+1),begin=BASE,end=SCRATCH-1); again=stream_shows(m); m.u.hook_del(hook); assert cost[0]<100000,cost
        assert again[:2]==([],draws)  # the scaled copy alone: nothing loaded
        src=bytes(m.u.mem_read(m.pixels[icon],40*40*4)); out=bytes(m.u.mem_read(m.get(frames[0]+0x14),96*96*4))
        at=lambda x,y: src[(y*40+x)*4:(y*40+x)*4+4]
        def sharp(f):  # pane_scaled's: the blend steepened by the 40 -> 96 stretch (191a3276), C's division towards 0
            d=f-128; q=abs(d)*96//40; return min(max((q if d>=0 else -q)+128,0),256)
        for x,y in ((0,0),(95,95),(48,17),(13,70)):
            sx,sy=max((2*x+1)*40*128//96-128,0),max((2*y+1)*40*128//96-128,0); x0,y0,fx,fy=sx>>8,sy>>8,sharp(sx&255),sharp(sy&255); x1,y1=min(x0+1,39),min(y0+1,39)
            near=[(at(x0,y0),(256-fx)*(256-fy)),(at(x1,y0),fx*(256-fy)),(at(x0,y1),(256-fx)*fy),(at(x1,y1),fx*fy)]
            a=sum(p[3]*k for p,k in near); want_px=bytes(sum(p[c]*p[3]*k for p,k in near)//a if a else 0 for c in range(3))+bytes([a>>16])
            assert out[(y*96+x)*4:(y*96+x)*4+4]==want_px,(x,y,out[(y*96+x)*4:(y*96+x)*4+4],want_px)
    if i==1: assert caption[0].endswith('…') and CHAR_PITCH*len(caption[0])<=182 and caption[0].startswith('A long'),caption
    else: assert caption==[text],(i,caption)
cost=[0]; hook=m.u.hook_add(UC_HOOK_CODE,lambda *a: cost.__setitem__(0,cost[0]+1),begin=BASE,end=SCRATCH-1)
stream_shows(m); m.u.hook_del(hook); assert cost[0]<100000,cost
cost_line('classic pane streaming',cost[0])
print(f'Classic pane on Streaming: {cost[0]} instructions'); passed()
# Row Art off and the dark half: the same rows and pane, the caption white on the pane in either half.
for rowart,light in (('0','1'),('1','0'),('0','0')):
    k=split_stream('0',rowart,light); kview=named(k,k.top,'scroll_view_streamsset'); stock_tidal(k,kview); stream_open(k)
    krows=k.nodes[kview]['children']; kb=k.nodes[krows[0]]['children'][0]
    assert [k.get(kb+O[o]) for o in ('W_X','W_Y','W_W','W_H')]==[0,0,O['HOME_SPLIT_W'],32],(rowart,light)
    k.art_size=(40,40); k.paint(kview); k.advance(10); k.paint(kview)
    loaded,draws,caption=stream_shows(k); assert loaded==['classic_light_stream_tidal'] and draws==[((0,0,40,40),PANE)] and caption==['TIDAL'],(rowart,light,loaded,draws,caption)
    assert k.letters[0]['color']==color_t(0xffffff),(rowart,light,k.letters[0]['color'])
    k.calls=[]; assert k.call()==11; loaded,draws,caption=stream_shows(k); assert loaded==['classic_light_stream_app'] and caption==['Soulseek'],(rowart,light,loaded,caption)
passed()
# A name a little too wide shrinks to fit, no further than three quarters of the count's size, and only then loses its end.
m.char_em=14/27; m.call(address=payload_syms['coverflow_home_row'],args=(sview,m.nodes[srows[3]]['children'][0],3,0),gap=0)
assert stream_shows(m)[2]==['Tidal Downloads'] and m.font[1]==23,(m.letters,m.font)
m.call(address=payload_syms['coverflow_home_row'],args=(sview,m.nodes[srows[1]]['children'][0],1,0),gap=0)
assert stream_shows(m)[2]==['A long name for \u2026'] and m.font[1]==20,(m.letters,m.font); m.char_em=0
# Touch: a row's press opens what the page's does; a row's tap selects as on the page.
m.calls=[]; f,ctx=m.handler(m.nodes[srows[1]]['children'][0],O['EVT_CLICK']); assert f==payload_syms['addon_open'],f; passed()
# A missing or broken card icon: the app's fallback. The list going, Return: the main list, the pane back to Streaming's row.
m.calls=[]; m.call(address=payload_syms['coverflow_home_row'],args=(sview,m.nodes[srows[1]]['children'][0],1,0),gap=0)
dimg=[c for c in m.nodes[m.nodes[srows[1]]['children'][0]]['children'] if m.nodes[c]['type']=='image'][0]; m.nodes[dimg]['image']=broken='file:///mnt/mmc/.deezer/icon-40.png'
m.image_fail=[broken]
loaded,draws,_=stream_shows(m); assert loaded==[broken,'classic_light_stream_app'] and draws==[((0,0,40,40),PANE)],(loaded,draws); m.image_fail=[]; passed()
m.calls=[]; assert m.call(O['KEY_RETURN'])==11 and m.nodes[lst]['visible'] and not m.nodes[slist]['visible'] and m.nodes[slist]['sensitive']==0 and ltitled(m,lbar,ltitle)=='Q2 Pod'; passed()
# Hold Return from a page over Home's open list: the main list under the closing windows, no slide; held on the open list itself, its Return's slide; on the main list, Now Playing as ever.
CONFIG['HOLDRETURN']='1'; hh=split_stream(); del CONFIG['HOLDRETURN']; hh.mock('netdisk_folder_clear','navigator_back_to_home','awake_screen','getFormatString','navigator_to_with_context','navigator_window_is_exist')
hh_home=hh.top; hh_main,hh_list=[named(hh,hh_home,n) for n in ('list_view_home','list_view_homestream')]; hh_view=named(hh,hh_home,'scroll_view_streamsset'); stock_tidal(hh,hh_view); stream_open(hh)
hh_page=hh.node('window','mostplayed_page'); hh.nodes[hh.wm]={'children':[hh_home,hh_page]}; hh.top=hh_page; hh.nodes[hh_main]['animated']=None; hh.calls=[]
assert long_return(hh)==0 and destinations(hh)[0][0]=='navigator_back_to_home' and hh.nodes[hh_main]['visible'] and not hh.nodes[hh_list]['visible'] and hh.nodes[hh_main]['animated'] is None; passed()
stock_tidal(hh,hh_view); hh.top=hh_home; stream_open(hh); hh.call(170,gap=0); hh.calls=[]; assert long_return(hh)==0 and not destinations(hh) and hh.nodes[hh_main]['visible'] and hh.nodes[hh_main]['animated']=='x' and not hh.nodes[hh_list]['visible']; passed()
hh.call(170,gap=0); hh.calls=[]; assert long_return(hh)==0 and destinations(hh)[0][0]=='navigator_switch_to_with_context'; passed()
# ... application_init's first window, the system bar, lies under Home: Home's still the bottom page.
CONFIG['HOLDRETURN']='1'; hb=split_stream(); del CONFIG['HOLDRETURN']; hb.mock('netdisk_folder_clear','navigator_back_to_home','awake_screen','getFormatString','navigator_to_with_context','navigator_window_is_exist')
hb_home=hb.top; hb_main,hb_list=[named(hb,hb_home,n) for n in ('list_view_home','list_view_homestream')]; hb_view=named(hb,hb_home,'scroll_view_streamsset'); stock_tidal(hb,hb_view); stream_open(hb)
hb_bar=hb.node('window','system_bar'); hb.word(syms['system_bar'],hb_bar); hb_page=hb.node('window','mostplayed_page'); hb.nodes[hb.wm]={'children':[hb_bar,hb_home,hb_page]}; hb.top=hb_page; hb.calls=[]
assert long_return(hb)==0 and destinations(hb)[0][0]=='navigator_back_to_home' and hb.nodes[hb_main]['visible'] and not hb.nodes[hb_list]['visible']; passed()
# Open it again: the list is rebuilt, and no old row is read.
stock_tidal(m,sview); m.calls=[]; assert stream_open(m)==0 and len(m.nodes[sview]['children'])==6 and m.nodes[slist]['visible']; assert stream_shows(m)[0]==['classic_light_icon_wave']; passed()
# The list's rows are Home's, not the page's: the list layouter, which matches the view by name, maps none of them to settings rows.
sbefore=[(wbox(m,b),[wbox(m,c) for c in m.nodes[b]['children']]) for b in (m.nodes[r]['children'][0] for r in m.nodes[sview]['children'])]
m.handlers[O['LIST_VIEW_LAYOUT']]='stock_layout'; assert m.call(address=payload_syms['ipod_list_layout'],args=(0x1234,sview,0,0),gap=0)==0 and sbefore==[(wbox(m,b),[wbox(m,c) for c in m.nodes[b]['children']]) for b in (m.nodes[r]['children'][0] for r in m.nodes[sview]['children'])]; passed()
# Full and Carousel: stock's page, no list.
for mode in ('1','2'):
    m=split_stream(mode); f,ctx=m.handler(named(m,m.top,'img_services'),O['EVT_CLICK']); m.calls=[]; m.call(address=f,args=(ctx,m.event,0,0),gap=0)
    assert any(c[0]=='on_home_stream_onclick' for c in m.calls) and not any(c[0]=='stock_stream' for c in m.calls),mode
passed()
# Configuration's switches reach Streaming's rows wherever they are: Home's filled list in Split, the page over Home's empty list in Full.
m=split_stream(); sview=named(m,m.top,'scroll_view_streamsset'); stock_tidal(m,sview); stream_open(m); home=m.top
m.nodes[m.wm]=dict(type='window_manager',name='',children=[home],visible=1)
rows=m.nodes[sview]['children']; b=m.nodes[rows[-1]]['children'][0]; m.click(b); m.page=m.top; assert m.nodes[m.page]['name']=='streamconf_page'
m.row(3); assert m.config['STREAMHIDE']=='TIDAL' and not m.nodes[rows[0]]['visible']; m.row(3); assert m.nodes[rows[0]]['visible']; passed()
m=split_stream('1'); home=m.top; empty=named(m,home,'scroll_view_streamsset'); assert not m.nodes[empty]['children']
page=stream_rows(m); stream=m.top; m.nodes[m.wm]=dict(type='window_manager',name='',children=[home,stream],visible=1); view=m.find('scroll_view',stream)
m.click(page['Configuration']); m.page=m.top; m.row(4); assert m.config['STREAMHIDE']=='soulseek' and not m.nodes[m.nodes[view]['children'][1]]['visible'] and not m.nodes[empty]['children']; passed()
# Card games (addon.c, q2app game=1): Library's Games lists them, Streaming doesn't. A row runs the binary
# over the screen; each input event reaches its socket as a text datagram instead of the UI (a held Return
# ends it), but the music's keys stay stock's; the wheel's raw travel goes once a poll, and its end gives
# the wheel back.
m=AppMachine(); card_app(m,'fidget','name=Buddy\ngame=1\n'); assert 'Buddy' not in stream_rows(m)
def fn(name,*args): return m.call(address=payload_syms[name],args=(args+(0,0,0,0))[:4],gap=0,clear=False,count=5_000_000)
assert fn('addon_games')==1 and m.text(fn('addon_game_name',0))=='Buddy' and fn('addon_game_front')==0
m.forked=0; m.execs=[]; fn('addon_game_start',0); assert m.execs[-1][:2]==('/mnt/mmc/.fidget/q2-fidget',)*2  # the child
assert m.env[0]=='Q2_POPUP' and m.env[1].split()[0] in ('minimal','modern','classic') and m.env[2]==1  # the theme's pop-up, set before its exec
m.forked=4243; assert fn('addon_game_start',0)==1 and fn('addon_game_front')==1 and m.get(payload_syms['wheel_raw'])==1
inp=HOOKS['window_manager_dispatch_input_event'][0]; m.handlers[inp+12]='stock_input'; GS='/tmp/q2-fidget.input.sock'
def game_event(kind,key=0,x=0,y=0,stock=False):
    m.calls=[]; m.sent=[]; m.word(m.event+O['EVENT_X'],x); m.word(m.event+O['EVENT_Y'],y)
    m.call(x or key,address=inp,args=(m.wm,m.event,0,0),event_type=kind,gap=0,clear=False)  # EVENT_KEY is EVENT_X's word
    assert ('stock_input' in [c[0] for c in m.calls])==stock,(kind,key)
    return [(t[1],t[5]) for t in m.sent]
assert game_event(O['EVT_KEY_UP'],O['KEY_CENTER'])==[('k u 218',GS)] and game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN'])==[('k d 170',GS)]
assert game_event(O['EVT_KEY_UP'],O['KEY_RETURN'])==[('k u 170',GS)]  # let go: not a hold
for k in ('KEY_PLAY','KEY_BACK_BTN','KEY_FWD_BTN'):
    for kind in ('EVT_KEY_DOWN','EVT_KEY_UP'): assert game_event(O[kind],O[k],stock=True)==[],(k,kind)
for kind,want in ((O['EVT_POINTER_DOWN']-1,'d'),(O['EVT_POINTER_MOVE_BEFORE']-1,'m'),(O['EVT_POINTER_UP_BEFORE']-1,'u'),(O['EVT_POINTER_ABORT'],'u')):
    assert game_event(kind,x=120,y=88)==[(f't {want} 88 199',GS)],kind  # the panel's (x, y) turned into the view's
m.word(payload_syms['wheel_travel'],0xffffffdb); m.sent=[]; m.waited=0; fn('addon_poll')
assert [t[1] for t in m.sent]==['w -37'] and m.get(payload_syms['wheel_travel'])==0 and fn('addon_game_front')==1
def poll(m):  # one pass: how many kills it sent (kill(2), o32 4037, to the game's pid)
    if not hasattr(m,'syscalls'): m.record_syscalls()
    m.calls=[]; sent=len(m.syscalls); m.call(address=payload_syms['addon_poll'],args=(0,0,0,0),gap=0,clear=False,count=5_000_000)
    return [s[:2] for s in m.syscalls[sent:]].count((4037,m.forked))
# Return held 700 ms ends it, timed here from its down (stock makes the long press after this hook); one
# that ignores the TERM is KILLed 3 s on; the held Return's release, after it has gone, stays out of Games.
assert game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN'])==[('k d 170',GS)]
for _ in range(12): m.now+=50; game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN'])  # its repeats: still the first down's hold
assert poll(m)==0
m.now+=101; assert poll(m)==1 and poll(m)==0  # 701: the stamps are odd (| 1), 0 being none
m.now+=3000; assert poll(m)==1
m.waited=4243; poll(m); assert fn('addon_game_front')==0 and m.get(payload_syms['wheel_raw'])==0
assert game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN'])==[] and game_event(O['EVT_KEY_UP'],O['KEY_RETURN'])==[]
assert game_event(O['EVT_KEY_UP'],O['KEY_RETURN'],stock=True)==[]
# Released before then: the game's Return, nothing ended.
m.waited=0; assert fn('addon_game_start',0)==1
game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN']); m.now+=300; assert game_event(O['EVT_KEY_UP'],O['KEY_RETURN'])==[('k u 170',GS)]
m.now+=1000; assert poll(m)==0
# A press stamped on an even millisecond rounds up (| 1), a poll in that same millisecond is before it: no hold.
m.now+=m.now&1; game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN']); assert poll(m)==0
game_event(O['EVT_KEY_UP'],O['KEY_RETURN'])
# Ended by a hold on an even millisecond, its TERM gets its time before any KILL.
m.now+=2; game_event(O['EVT_KEY_DOWN'],O['KEY_RETURN']); m.now+=702; assert poll(m)==1
m.now+=2999; assert poll(m)==0; m.now+=3; assert poll(m)==1
m.waited=4243; poll(m); game_event(O['EVT_KEY_UP'],O['KEY_RETURN'],stock=False); m.waited=0; assert fn('addon_game_start',0)==1
# Two minutes without input end it (TERM), counted from the last input, unless Smart Awake (IPOD KEEPLIT)
# holds it open and lit.
m.now+=90_000; game_event(O['EVT_KEY_UP'],O['KEY_CENTER']); m.now+=60_000; assert poll(m)==0
m.now+=60_000; assert poll(m)==1
m.waited=4243; poll(m); assert fn('addon_game_front')==0
def idle(m):
    m.now+=120_000; m.waited=0; return poll(m)>0
CONFIG['KEEPLIT']='1'; a=AppMachine(); del CONFIG['KEEPLIT']; card_app(a,'fidget','name=Buddy\ngame=1\n'); a.forked=4243
assert a.call(address=payload_syms['addon_games'],args=(0,0,0,0),gap=0,clear=False,count=5_000_000)==1
assert a.call(address=payload_syms['addon_game_start'],args=(0,0,0,0),gap=0,clear=False,count=5_000_000)==1
assert not idle(a) and not idle(a) and any(c[0]=='reset_poweroptions_timer' for c in a.calls); passed()
# A card game with the sound (q2app audio=1): the output is handed over before the fork (player_stop,
# the jack readied by dac_take) and the binary gets q2video's arguments: the device, and on Bluetooth or USB the
# volume (h: the DAC's own); Play/Pause and the side buttons reach it; the DAC stays on and nothing ends it for
# idling; the Shortcut opens it by id, -1 for an id no card app has.
g=AppMachine(); card_app(g,'beats','name=Beats\ngame=1\naudio=1\n'); GB='/mnt/mmc/.beats/q2-beats'; GS2='/tmp/q2-beats.input.sock'
def gn(name,*args): return g.call(address=payload_syms[name],args=(args+(0,0,0,0))[:4],gap=0,clear=False,count=5_000_000)
def start(way):
    g.way=way; g.forked=0; g.execs=[]; g.calls=[]; gn('addon_game_start',0)  # the child
    return [c[0] for c in g.calls]
assert gn('addon_games')==1 and gn('addon_game_audio')==0  # scanned: the game is listed, none runs
g.play=2  # start over a playing track
g.word(syms['g_dacoff_time'],0xffffffff); g.byte(syms['g_headset_output'],1); g.byte(syms['g_volume'],42); names=start(0)
take=[n for n in names if n in ('player_stop','config_outputchannel','mclSetPcmMode','mclSetMute','device_set_volume','fork')]
assert take==['player_stop','config_outputchannel','mclSetPcmMode','mclSetMute','device_set_volume','fork'] and g.execs[-1]==(GB,GB,'plughw:0,0','',0)
names=start(1); assert 'player_stop' in names and 'config_outputchannel' not in names and g.execs[-1]==(GB,GB,'plug:bluealsa','42',0)
g.play=1  # after the queue ends, hciplayer still owns the PCM
names=start(0); assert 'player_stop' not in names and names.index('mclOrderStop')<names.index('config_outputchannel')<names.index('fork')
g.byte(syms['g_usbvol_mode'],0); g.word(O['USB_MIXER'],0xfffffffe); start(2); assert g.execs[-1]==(GB,GB,'usb','h42',0)
g.way=0; g.forked=4243; assert gn('addon_game_start',0)==1 and gn('addon_game_front')==1 and gn('addon_game_audio')==1
g.handlers[inp+12]='stock_input'
def gevent(kind,key):
    g.calls=[]; g.sent=[]; g.word(g.event+O['EVENT_X'],0); g.word(g.event+O['EVENT_Y'],0)
    g.call(key,address=inp,args=(g.wm,g.event,0,0),event_type=kind,gap=0,clear=False)
    assert 'stock_input' not in [c[0] for c in g.calls],(kind,key)
    return [(t[1],t[5]) for t in g.sent]
assert gevent(O['EVT_KEY_DOWN'],O['KEY_PLAY'])==[('k d 171',GS2)] and gevent(O['EVT_KEY_UP'],O['KEY_PLAY'])==[('k u 171',GS2)]
assert gevent(O['EVT_KEY_DOWN'],O['KEY_BACK_BTN'])==[('k d 222',GS2)] and gevent(O['EVT_KEY_UP'],O['KEY_FWD_BTN'])==[('k u 223',GS2)]
assert gevent(O['EVT_KEY_LONG'],O['KEY_PLAY'])==[]  # eaten: no Play-hold action of stock's
g.word(syms['g_dacoff_time'],5); g.now+=120_001; g.waited=0; assert poll(g)==0 and g.get(syms['g_dacoff_time'])==0
g.now+=120_001; assert poll(g)==0 and any(c[0]=='reset_poweroptions_timer' for c in g.calls)
g.waited=4243; poll(g); assert gn('addon_game_front')==0 and gn('addon_game_audio')==0
g.waited=0; assert signed(gn('addon_open_app',g.string('nothere')))==-1 and gn('addon_game_front')==0
assert gn('addon_open_app',g.string('beats'))==0 and gn('addon_game_front')==1; passed()
# Stock's Baidu Netdisk row (a Chinese cloud drive; list_baidu's icon) is gone from Streaming, destroyed; its
# TIDAL row stays first.
m=AppMachine(); view=m.node('scroll_view','scroll_view_streamsset')
def stock_row(icon,label):
    item,b=m.node('list_item'),m.node('button'); m.nodes[b]['children']=[m.node('image',image=icon),m.node('hscroll_label',text=label)]
    m.nodes[item]['children']=[b]; return item
tidal,baidu=stock_row('list_tidal','TIDAL'),stock_row('list_baidu','Baidu Netdisk'); m.nodes[view]['children']=[tidal,baidu]
m.top=m.node('window','stream_page',[view])
assert m.call(address=HOOKS['stream_page_init'][0],args=(m.top,5,0,0),gap=0,count=5_000_000)==0
kids=m.nodes[view]['children']; assert kids[0]==tidal and baidu not in kids and m.nodes[baidu].get('destroyed') and len(kids)==5,len(kids); passed()
# Streaming's Configuration: after the download order, a switch row per service Streaming lists
# (stock's TIDAL, the card apps, Tidal Downloads, AirPlay), all on when
# Q2POD STREAMHIDE is missing. Centre switches one off and hides its Streaming row at once, again shows
# it; card apps are kept by id, the others by a fixed upper-case key. Configuration always shows.
m=AppMachine(); card_app(m,'deezer','name=Deezer\n'); rows=stream_rows(m); stream=m.top
m.nodes[m.wm]=dict(type='window_manager',name='',children=[stream],visible=1)
view=m.find('scroll_view',stream)
def streaming():
    kids=m.nodes[view]['children']
    return [m.nodes[kids[0]]['visible']]+[m.nodes[m.nodes[m.nodes[r]['children'][0]]['children'][1]]['text'] for r in kids[1:] if m.nodes[r]['visible']]
assert streaming()==[1,'Deezer','Soulseek','Tidal Downloads','AirPlay','Configuration']
m.click(rows['Configuration']); m.page=m.top; assert m.nodes[m.page]['name']=='streamconf_page'
SVC=['TIDAL','Deezer','Soulseek','Tidal Downloads','AirPlay']
assert m.labels()==['Configuration','Tidal Cache: 2 GB','Stop Streaming Services','Tidal Downloads: Newest',*SVC]
m.row(2); assert m.labels()[3]=='Tidal Downloads: Title'
assert [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']==[(1,'Q2POD','TIDALTITLE')]
def ticks(): return [switch(m,i)=='switch_on' for i in range(3,len(m.rows()))]  # Shanling's switches
assert ticks()==[True]*5
m.row(4); assert m.config['STREAMHIDE']=='deezer' and ticks()==[True,False,True,True,True]
assert streaming()==[1,'Soulseek','Tidal Downloads','AirPlay','Configuration']
m.row(7); m.row(3); assert m.config['STREAMHIDE']=='deezer,AIRPLAY,TIDAL'
assert streaming()==[0,'Soulseek','Tidal Downloads','Configuration']
m.row(4); assert m.config['STREAMHIDE']=='AIRPLAY,TIDAL' and ticks()==[False,True,True,True,False]
assert streaming()==[0,'Deezer','Soulseek','Tidal Downloads','Configuration']
m.row(7); m.row(3); assert m.config['STREAMHIDE']=='' and ticks()==[True]*5; passed()
# Saved: the next Streaming leaves them out, an app by its id whatever its place by name.
m=AppMachine(); card_app(m,'deezer','name=Deezer\n'); m.config['STREAMHIDE']='soulseek,AIRPLAY,SPOTIFY'
rows=stream_rows(m); view=m.find('scroll_view',m.top)
assert streaming()==[1,'Deezer','Tidal Downloads','Configuration']
m.click(rows['Configuration']); m.page=m.top; assert ticks()==[True,True,False,True,False]; passed()  # SPOTIFY: a key from before Spotify was a card app, kept
# Soulseek: q2-soulseek from the card's .soulseek folder.
SLABELS=['Soulseek','Phone Remote','192.168.1.23:8080','Search','Online as alice','Downloads','None yet','Sharing: Off',
         'Nothing is shared','Stop Soulseek','']
# Classic: a card app's next level pushes in from the right once its rows arrive, Return's from the
# left; opening the page, the Loading level and a refresh at one level do not. Minimal: no animator.
for t,want in (('0',[]),('1',[(375,0),(-375,0)])):
    m=app_levels(t); m.pick(2); assert m.labels()==['Loading…'] and m.x_pushes()==[]
    m.answer('ok','','',[('info','','No downloads yet','','','')]); assert m.x_pushes()==want[:1],(t,m.x_pushes())
    lv=m.get(m.find('scroll_view',m.page)+O['W_PARENT']); assert not want or (m.nodes[lv]['animated_ms'],m.nodes[lv]['animated_easing'])==(200,8)
    assert signed(m.get(lv+O['W_X']))==(want[0][0] if want else 0); m.advance(200); assert m.get(lv+O['W_X'])==0
    m.back(); assert m.labels()==['Loading…'] and m.x_pushes()==want[:1]
    m.answer('ok','refresh','',SMENU); assert m.x_pushes()==want
    m.advance(2000); m.answer('ok','refresh','',[*SMENU[:2],('list','downloads','Downloads','1 downloading','',''),*SMENU[3:]])
    assert '1 downloading' in m.labels() and m.x_pushes()==want,t; passed()
# An error at the next level pushes as its rows would, once: its Retry's own Loading and rows do not.
m=app_levels('1'); m.pick(2); m.answer('fail','No list','',[]); assert m.labels()[0]=='No list' and m.x_pushes()==[(375,0)]
m.pick(0); assert m.labels()==['Loading…']; m.answer('ok','','',[('info','','Row','','','')]); assert m.x_pushes()==[(375,0)]; passed()
# Left while its level loads: the next open owes no push.
m=app_levels('1'); m.pick(2); m.back(); m.back(); m.destroy(m.page); m.open(); m.answer('ok','refresh','',SMENU); assert m.x_pushes()==[],m.x_pushes(); passed()
# No animator (allocation failure): the level shows at x 0 at once.
m=app_levels('1'); m.prop_fail=True; m.pick(2); m.answer('ok','','',[('info','','Row','','','')])
assert m.x_pushes()==[] and m.get(m.get(m.find('scroll_view',m.page)+O['W_PARENT'])+O['W_X'])==0; passed()
# Sections (addon.c sec_take, swipe; docs/internals.md): a first reply whose message is "sections" makes
# its list rows the sections (other kinds left out), and the first opens at once in its place, titled
# with its name and position, no push. A sideways swipe on it opens the next (to the left) or the previous (to the
# right), its list pushed in from that side; none past the ends. The swipe's moves and lift are the
# page's (STOP), the rows told the touch is gone once; a short one, an up-and-down drag or a touch on a
# deeper level changes nothing, and Back from a deeper level returns to the section.
SECS=[('list','downloads','Downloads','','',''),('info','','Not a section','','',''),('list','shares','Shared','','bob',''),
      ('list','search','Search','','','')]
m=at_theme('1',SlskMachine); m.mock('widget_animator_prop_create','widget_animator_prop_set_params','widget_animator_start','widget_dispatch_event_to_target_recursive')
m.open(); m.answer('ok','sections','',SECS); assert m.requests[-1]==('menu',) and m.labels()==['Loading…']
m.answer('ok','','',[('info','','No downloads yet','','','')]); assert m.requests[-1]==('downloads',) and m.labels()[:2]==['Downloads 1/3','No downloads yet'] and m.x_pushes()==[]; passed()
m.calls=[]; assert sec_swipe(m,-100)==(11,11) and sec_aborts(m)==([m.page],[m.page]) and m.labels()==['Loading…']
m.answer('ok','','',[('list','share','Music','','',''),('info','','Films','','','')]); assert m.requests[-1]==('shares','bob') and m.labels()[:2]==['Shared 2/3','Music'] and m.x_pushes()==[(375,0)]
sec_swipe(m,-100); m.answer('ok','','',[('info','','Find files','','','')]); assert m.labels()[:2]==['Search 3/3','Find files'] and m.x_pushes()==[(375,0)]*2
asked=len(m.threads); assert sec_swipe(m,-100)==(11,11) and len(m.threads)==asked and m.labels()[0]=='Search 3/3'  # past the last: nothing
sec_swipe(m,100); m.answer('ok','','',[('list','share','Music','','',''),('info','','Films','','','')])
assert m.requests[-1]==('shares','bob') and m.labels()[:2]==['Shared 2/3','Music'] and m.x_pushes()==[(375,0)]*2+[(-375,0)]; passed()
asked=len(m.threads)
assert sec_swipe(m,-50)==(11,11) and len(m.threads)==asked  # taken (25 px sideways), too short at the lift
m.calls=[]; assert sec_swipe(m,-70,100)==(0,0) and len(m.threads)==asked and sec_aborts(m)==([],[])  # the list's
m.pick(0); m.answer('ok','','',[('info','','Song','','','')]); assert m.labels()[:2]==['Music','Song']
asked=len(m.threads); assert sec_swipe(m,-100)==(0,0) and len(m.threads)==asked and m.labels()[0]=='Music'
m.back(); m.answer('ok','','',[('list','share','Music','','','')]); assert m.requests[-1]==('shares','bob') and m.labels()[:2]==['Shared 2/3','Music']; passed()
# The previous before the first: nothing. An app whose first reply has no "sections" never swipes.
sec_swipe(m,100); m.answer('ok','','',[('info','','No downloads yet','','','')]); asked=len(m.threads)
assert sec_swipe(m,100)==(11,11) and len(m.threads)==asked and m.labels()[0]=='Downloads 1/3'
m=SlskMachine(); m.open(); m.answer('ok','','',SMENU); asked=len(m.threads); assert sec_swipe(m,-100)==(0,0) and len(m.threads)==asked and m.labels()==SLABELS; passed()
# Sections are taken once: a section that answers "sections" as well shows its rows as a list, not asked again.
m=SlskMachine(); m.open(); m.answer('ok','sections','',SECS); asked=len(m.threads); m.answer('ok','sections','',SECS)
assert m.requests[-1]==('downloads',) and len(m.threads)==asked and m.labels()[:2]==['Downloads 1/3','Downloads'],m.labels(); passed()
# Gone from the card since Streaming listed it: the page says so and nothing starts.
m=SlskMachine(); m.gone(); m.open()
assert m.labels()==["Soulseek isn't on the card",'Install it again in Library → App Store'] and not m.systems and not m.threads
m.row(0); assert not m.threads; m.poll(); assert not m.systems; m.close(); passed()
# With it: started, the menu asked; no socket yet is the add-on starting, asked again; its rows.
m=SlskMachine(); m.open(); assert m.systems==['Q2_APP_DIR=/mnt/mmc/.soulseek /bin/sh /mnt/mmc/.soulseek/run'] and m.labels()==['Loading…']
m.worker(); assert m.labels()==['Starting Soulseek…']; m.advance(500)
m.answer('ok','refresh','',SMENU); assert m.requests[-1]==('menu',) and m.labels()==SLABELS; passed()
# A live level is asked again every 2 s while on top; the same rows aren't rebuilt, and changed texts in the
# same rows are written in place (relabel), their selected row kept.
rows=m.rows(); m.nodes[m.find('scroll_view')]['_ringnav_index']=2; m.advance(2000); m.worker()
assert len(m.requests)==2 and m.requests[-1]==("menu",) and m.rows()==rows
changed=[*SMENU[:2],('list','downloads','Downloads','1 downloading','',''),*SMENU[3:]]
m.advance(2000); m.answer('ok','refresh','',changed)
assert m.rows()==rows and m.labels()[6]=='1 downloading' and m.nodes[m.find('scroll_view')]['_ringnav_index']==2,(m.labels(),m.nodes[m.find('scroll_view')].get('_ringnav_index'))
# A row losing its detail changes the rows: rebuilt.
gone=[*SMENU[:2],('list','downloads','Downloads','','',''),*SMENU[3:]]; m.advance(2000); m.answer('ok','refresh','',gone)
assert m.rows()!=rows and 'None yet' not in m.labels() and '1 downloading' not in m.labels(),m.labels(); passed()
# A list row opens its level; Back asks for the menu again, the row kept.
m.pick(2); m.answer('ok','refresh','',[('info','','No downloads yet','Search, then press a file','','')])
assert m.requests[-1]==('downloads',) and m.labels()==['Downloads','No downloads yet','Search, then press a file']; asked=len(m.threads); m.row(0); assert len(m.threads)==asked
m.back(); m.answer('ok','refresh','',changed)
assert m.requests[-1]==('menu',) and m.nodes[m.find('scroll_view')]['_ringnav_index']==2,(m.requests[-1],m.nodes[m.find('scroll_view')].get('_ringnav_index'))
# An action row sends its op with its context, toasts the reply's message and asks for the level again.
m.pick(3); m.answer('ok','Sharing: While charging','',[])
assert m.requests[-1]==('set','sharing') and m.toasts[-1][3]=='Sharing: While charging',(m.requests[-1],m.toasts[-1:])
m.answer('ok','refresh','',SMENU); assert m.requests[-1]==('menu',) and m.labels()==SLABELS; passed()
# A progress row (kind progress, position permille): its title left and subtitle right on one line over a
# flat 8 px bar the caption's width, square, no knob: a dim track, then the accent's light tone filled
# position/1000 of it from the left; 1500 or a number beyond a long draws full, a negative or unparsable one
# or one beyond a long's negative empty (strtol saturates, so the clamp is defined); a press does nothing,
# nor does a held Play/Pause. (A title's % comes escaped, %25, as any Q2SPOT/1 field's.)
PROG=[('progress','','47%25','112 of 240 songs','','470'),('progress','','Done','','','1500'),('progress','','Queued','','','x'),('progress','','Behind','','','-50'),
      ('progress','','Huge','','','99999999999999999999'),('progress','','Deep','','','-99999999999999999999')]
m.pick(2); m.answer('ok','refresh','',PROG); assert m.labels()[:3]==['Downloads','47%','112 of 240 songs'],m.labels()
def prog_bar(i): return next(v for v in m.nodes if m.nodes[v]['type']=='view' and m.get(v+O['W_PARENT'])==m.rows()[i])
def prog_paint(i): m.rounded.clear(); m.bands.clear(); m.call(address=HOOKS['widget_on_paint_border'][0],args=(prog_bar(i),m.canvas,0,0)); return [b[:4] for b in m.bands]
x,w=O['CF_EDGE'],375-2*O['CF_EDGE']
assert wbox(m,prog_bar(0))==(x,44,w,8),wbox(m,prog_bar(0))
assert prog_paint(0)==[(0,0,w,8),(0,0,w*470//1000,8)] and not m.rounded and m.bands[0][4]==0xff3a3a3a!=m.bands[1][4],(m.bands,m.rounded)
assert prog_paint(1)==[(0,0,w,8),(0,0,w,8)] and prog_paint(2)==prog_paint(3)==[(0,0,w,8)] and prog_paint(4)==prog_paint(1) and prog_paint(5)==prog_paint(2) and not m.rounded,(m.bands,m.rounded)
# A live refresh with the same rows moves the bar and the texts in place, the rows kept.
PROG2=[('progress','','51%25','122 of 240 songs','','510'),*PROG[1:]]; prog_rows=m.rows()
m.advance(2000); m.answer('ok','refresh','',PROG2)
assert m.rows()==prog_rows and m.labels()[:3]==['Downloads','51%','122 of 240 songs'] and prog_paint(0)==[(0,0,w,8),(0,0,w*510//1000,8)],m.labels()
asked=len(m.threads); m.pick(0); assert len(m.threads)==asked
m.top=m.page; m.status=m.alloc(0x200); m.nodes[m.find('scroll_view')]['_ringnav_index']=0; m.press(80); assert m.hold()!=11 and len(m.threads)==asked
m.back(); m.answer('ok','refresh','',SMENU); passed()
# Under Classic a progress row is a two-line row (caption [20,-1,335,28], detail [20,28,335,18]): the title and
# subtitle, in the detail's face and size, share the caption's box, an empty subtitle's row too, and the bar fills the
# detail's box (28 = 28 + (18 - 17) / 2). The bar is the scrubber's whole 17-row gloss: the track's rows over its width, the
# fill's over the filled part, never the flat dim track (PROGRESS_TRACK), and none of the reflection's rows.
pn=classic_light_on(classic_light_new(SlskMachine)); pn.open(); pn.worker(); pn.advance(500); pn.answer('ok','refresh','',SMENU)
pn.pick(2); pn.answer('ok','refresh','',PROG[:2])
def pbar(i): return next(v for v in pn.nodes if pn.nodes[v]['type']=='view' and pn.get(v+O['W_PARENT'])==pn.rows()[i])
for i in range(2):
    t,s,bar=pn.nodes[pn.rows()[i]]['children'][:3]
    assert box(pn,t)==[20,-1,201,28] and box(pn,s)==[221,-1,134,28] and box(pn,bar)==[20,28,335,17],(box(pn,t),box(pn,s),box(pn,bar))
assert (pn.nodes[s]['style:normal:font_name'],pn.nodes[s]['style:normal:font_size'])==('default',17)
pn.bands.clear(); pn.call(address=HOOKS['widget_on_paint_border'][0],args=(pbar(0),pn.canvas,0,0))
bw=335; fw=bw*470//1000; rows=[(0,i,bw,1) for i in range(17)]; fills=[(0,i,fw,1) for i in range(17)]
assert [b[:4] for b in pn.bands if b[2]==bw]==rows and [b[:4] for b in pn.bands if b[2]==fw]==fills
assert not [b for b in pn.bands if b[4]==0xff3a3a3a]; pn.close(); passed()
# Covers (addon.c art_rows, art_row): a row's cover is /tmp/q2-<id>.art/<key>.jpg, key the FNV-1a 32 of its URI, a
# tab and its context, in 8 lowercase hex digits, at most 128 px either way. One cover in a list draws its rows as stock Tidal's: 78 px
# high, the 64 px cover (scaled to fit) at the theme's left, the title over the subtitle beside it, a row without
# a file keeping the room empty when a row of its URI has one (art_tall), else a plain row's height, and a row that
# opens a page its chevron. Without a file for any row (another row's key is no match), or with a progress row, the
# list is as before.
ART_JPEG=bytes.fromhex('ffd8ffc0001108004000400301')+bytes(16)  # all picture_size reads
COVERS=[('list','album','One','An Artist','al-1','playalbum'),('local','/mnt/mmc/.soulseek/Two.flac','Two','','','')]
def covers(files=(),rows=COVERS,msg='',cursor=''):
    c=SlskMachine(); c.open(); c.answer('ok','refresh','',SMENU)
    for f in files: c.files[f]=bytearray(ART_JPEG)
    c.pick(2); c.answer('ok',msg,cursor,rows); return c
for files in ((),(art_file('album','al-2'),)):
    c=covers(files); assert c.labels()==['Downloads','One','An Artist','Two',''] and heights(c)==[64,64] and not cover_images(c),(c.labels(),heights(c))
c=covers((art_file('album','al-1'),),[COVERS[0],('progress','','Half','','','500')])
assert heights(c)==[64,64] and not cover_images(c); passed()
c=covers((art_file('album','al-1'),)); x=O['CF_EDGE']; tx=x+76; plain=covers()
assert c.labels()==['Downloads','One','An Artist','Two',''],c.labels()
assert c.nodes[c.get(c.find('scroll_view')+O['W_PARENT'])]['item_height']==0 and heights(c)==[78,64] and [c.get(r+O['W_Y']) for r in c.rows()]==[0,78]
title,detail,img,_=c.nodes[c.rows()[0]]['children']; cap,det=[box(plain,k) for k in plain.nodes[plain.rows()[0]]['children'][:2]]; dy=(78-heights(plain)[0])//2
assert c.nodes[img]['image']=='file://'+art_file('album','al-1') and c.nodes[img]['draw_type']==4 and box(c,img)==[x,7,64,64],box(c,img)
assert box(c,title)==[tx,cap[1]+dy,316-tx,cap[3]] and box(c,detail)==[tx,det[1]+dy,316-tx,det[3]] and chevron(c,0),(box(c,title),box(c,detail))
two,_=c.nodes[c.rows()[1]]['children']; assert box(c,two)==[tx,0,375-x-tx,64],box(c,two)
c=covers((art_file('album','al-1'),),[COVERS[0],('list','album','Three','','al-3',''),COVERS[1]])
assert heights(c)==[78,78,64] and [c.get(r+O['W_Y']) for r in c.rows()]==[0,78,156] and len(cover_images(c))==1; passed()
# Its later pages (page_next) join it, rows of a URI with no cover and the trailing Loading… one plain, the rows shown kept.
more=[(*COVERS,*[('info','',f'Row {i}','','','') for i in range(8)]),[('info','','Last','','','')]]
c=covers((art_file('album','al-1'),),more[0],'pages','c1'); rows=c.rows()
assert c.labels()[-2]=='Loading…' and heights(c)==[78]+[64]*10,(c.labels()[-3:],heights(c))
c.answer('ok','pages','',more[1]); assert c.requests[-1]==('downloads','c1') and c.rows()[:10]==rows[:10] and c.labels()[-2]=='Last'
assert heights(c)==[78]+[64]*10 and c.get(c.find('scroll_view')+O['VIEW_CONTENT_H'])==78+10*64 and len(cover_images(c))==1; passed()
# Search: the T9 box, its OK opening "search" for the text, escaped.
m.pick(1); edit=m.find('edit'); assert m.nodes[edit]['tips']=='Search Soulseek'
m.nodes[edit]['text']='aphex\ttwin'; f,ctx=m.handler(edit,O['EVT_VALUE_CHANGED'])
assert m.call(address=f,args=(ctx,m.event,0,0),gap=0,count=5_000_000)==0; m.advance(0,clear=False)
m.answer('ok','refresh','50',[('action','download','01 Xtal.flac','bob · FLAC 16/44.1 · 31 MB · free','12.3','downloadfolder')])
assert m.wire[-1].endswith(b'\tsearch\taphex%09twin\n'),m.wire[-1]
assert m.labels()==['aphex\ttwin','01 Xtal.flac','bob · FLAC 16/44.1 · 31 MB · free','More…',''],m.labels()
# A press downloads the file; Play/Pause held, the hold op (its whole folder); More… the next page.
m.pick(0); m.answer('ok','Downloading 01 Xtal.flac','',[]); assert m.requests[-1]==('download','12.3') and m.toasts[-1][3]=='Downloading 01 Xtal.flac'
m.answer('ok','refresh','50',[('action','download','01 Xtal.flac','bob','12.3','downloadfolder')])
m.top=m.page; m.status=m.alloc(0x200); m.nodes[m.find('scroll_view')]['_ringnav_index']=0; m.press(80)
assert m.hold()==11; m.answer('ok','Downloading the folder','',[]); assert m.requests[-1]==('downloadfolder','12.3') and m.toasts[-1][3]=='Downloading the folder'
m.answer('ok','refresh','50',[('action','download','01 Xtal.flac','bob','12.3','downloadfolder')])
m.pick(1); m.answer('ok','','100',[('info','','Second','','','')]); assert m.requests[-1]==('search','aphex%09twin','50'),m.requests[-1]
# More… again: the list's own arguments and the newest cursor alone, Q2SPOT/1's last argument (not each cursor
# after the ones before, "search aphex 50 100", which a card app reads as the second page again).
m.pick(1); m.answer('ok','','',[]); assert m.requests[-1]==('search','aphex%09twin','100'),m.requests[-1]
m.back(); m.answer('ok','','100',[('info','','Second','','','')]); assert m.requests[-1]==('search','aphex%09twin','50'); passed()
# Full lists (addon.c page_next): a reply whose message is "pages" (the app opts in) and that has a cursor is
# followed by its next pages, each asked with the list's own arguments and the newest cursor (as More… asks),
# their rows added to the same list under a Loading… row that does nothing, the rows on screen, the selected row
# and the scroll left as they are, until no cursor is left. Any other reply with a cursor keeps More… (above), a
# live one as well: its 2 s refresh asks the first page alone.
def arts(k,n=50): return [('list','artist',f'Artist {k*50+i:03}','',f'ar-{k*50+i}','playartist') for i in range(n)]
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0))
view=s.find('scroll_view'); rows=s.rows(); assert len(rows)==51 and s.labels()[-2:]==['Loading…',''],s.labels()[-2:]
asked=len(s.threads); s.pick(50); assert len(s.threads)==asked
s.nodes[view]['_ringnav_index']=7; s.word(view+O['SCROLL_Y'],6*64); y=s.get(view+O['SCROLL_Y'])  # row 7 on screen
s.answer('ok','pages','c2',arts(1)); assert s.requests[-1]==('downloads','c1') and s.rows()[:50]==rows[:50] and len(s.rows())==101,s.requests[-1]
assert s.nodes[view]['_ringnav_index']==7 and s.get(view+O['SCROLL_Y'])==y and s.get(view+O['VIEW_CONTENT_H'])==101*64
s.answer('ok','pages','',arts(2,20)); assert s.requests[-1]==('downloads','c2') and len(s.rows())==120 and s.labels()[-2:]==['Artist 119','']
t=len(s.threads); s.advance(2000); assert len(s.threads)==t; passed()
# A page landing while another window is on top leaves ringnav's list state (its load) to that window's list:
# the rows, count and selection are kept for when the page is on top again.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0))
view=s.find('scroll_view'); s.nodes[view]['_ringnav_index']=7; s.word(s.page+O['W_PARENT'],s.wm)
other=s.node('window','playing_page'); s.word(other+O['W_PARENT'],s.wm); s.top=other
loads=[]; s.u.hook_add(UC_HOOK_CODE,lambda u,a,n,_: loads.append(a),begin=payload_syms['load'],end=payload_syms['load'])
s.answer('ok','pages','c2',arts(1)); assert not loads and len(s.rows())==101
assert s.nodes[view]['_ringnav_count']==101 and s.nodes[view]['_ringnav_index']==7; passed()
# A press on Loading… stays nothing when its page lands before the press's timer runs (go() then finds a row at
# its index): the page's tick takes the reply first, the press's timer (if any) held back till after.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0))
s.nodes[s.find('scroll_view')]['_ringnav_index']=50; before=s.next_timer; f,ctx=s.handler(s.rows()[50],O['EVT_CLICK'])
assert s.call(address=f,args=(ctx,s.event,0,0),gap=0,count=5_000_000)==0
for g in [g for g in s.timers if g>=before]: s.timers[g]=(s.now+1000,*s.timers[g][1:])
s.serve=lambda op,args:('ok','pages','',arts(1)); worker,arg=s.threads[-1]; assert s.call(address=worker,args=(arg,0,0,0),gap=0,count=5_000_000)==0
t=len(s.threads); s.advance(500); assert len(s.rows())==100; s.advance(1000)
assert len(s.threads)==t and len(s.rows())==100 and s.labels()[1]=='Artist 000',(len(s.threads)-t,s.labels()[:3]); passed()
# Play/Pause held on an appended row sends its hold op; the level is asked again from its first page (the action
# may change it) and the row comes back once its page is there, as after Back from a row's level.
s.top=s.page; s.status=s.alloc(0x200); s.nodes[view]['_ringnav_index']=70; s.press(80); assert s.hold()==11
s.answer('ok','Playing Artist 070','',[]); assert s.requests[-1]==('playartist','ar-70'),s.requests[-1]
s.answer('ok','pages','c1',arts(0)); view=s.find('scroll_view'); assert s.nodes[view]['_ringnav_index']==50
s.answer('ok','pages','c2',arts(1)); assert s.nodes[view]['_ringnav_index']==70; s.answer('ok','pages','',arts(2,20))
s.pick(105); s.answer('ok','','',[]); s.back(); s.answer('ok','pages','c1',arts(0)); s.answer('ok','pages','c2',arts(1)); s.answer('ok','pages','',arts(2,20))
assert s.requests[-3:]==[('downloads',),('downloads','c1'),('downloads','c2')] and s.nodes[s.find('scroll_view')]['_ringnav_index']==105; passed()
# Without "pages" (every app before it: q2-deezer, q2-soulseek, q2-filebrowser) a reply with a cursor keeps
# More… and nothing more is asked; a later page without it ends the list at More… as well.
s.back(); s.answer('ok','refresh','',SMENU); s.pick(2); t=len(s.threads); s.answer('ok','','c1',arts(0))
assert len(s.threads)==t and len(s.rows())==51 and s.labels()[-2:]==['More…',''],s.labels()[-2:]
s.back(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0)); t=len(s.threads); s.answer('ok','','c2',arts(1))
assert s.requests[-1]==('downloads','c1') and len(s.threads)==t and len(s.rows())==101 and s.labels()[-2:]==['More…',''],s.labels()[-2:]; passed()
# At ADDON_PAGES replies (500 rows, under ringnav's 512) the list stops at More…, which asks for the rest as a
# level of its own; a page that fails ends the list at More… too, its rows kept, nothing asked again. (A fresh
# machine: the mock's memory isn't freed.)
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2)
for k in range(10): s.answer('ok','pages',f'c{k+1}',arts(k))
assert len(s.rows())==501 and s.labels()[-2:]==['More…',''] and s.requests[-1]==('downloads','c9'); t=len(s.threads); s.advance(2000); assert len(s.threads)==t
s.pick(500); s.answer('ok','pages','c11',arts(10,30)); assert s.requests[-1]==('downloads','c10')
s.answer('error','Server down','',[]); assert s.requests[-1]==('downloads','c11') and len(s.rows())==31 and s.labels()[-2:]==['More…','']
t=len(s.threads); s.advance(2000); assert len(s.threads)==t; passed()
# Windows (caps word "window", addon.c page_to): a page row shows the level's own list from its context's
# cursor in the level's place, not as a level over it. Next page selects the row after Previous page,
# Previous page the list's last row once its pages are in, and Back leaves the list (the menu asked again).
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2)
s.answer('ok','pages','c1',arts(0)); s.answer('ok','','',[*arts(1,49),('page','next','Next page','','c200','')])
assert len(s.rows())==100 and s.labels()[-2:]==['Next page',''],s.labels()[-2:]  # a plain row, its subtitle empty
s.pick(99); assert s.labels()==['Loading…'],s.labels()
s.answer('ok','pages','c250',[('page','prev','Previous page','','c0',''),*arts(4,49)]); assert s.requests[-1]==('downloads','c200'),s.requests[-1]
assert s.labels()[:4]==['Downloads','Previous page','','Artist 200'] and s.nodes[s.find('scroll_view')]['_ringnav_index']==1,(s.labels()[:4],s.nodes[s.find('scroll_view')]['_ringnav_index'])
s.answer('ok','','',arts(5,10)); assert s.requests[-1]==('downloads','c250') and len(s.rows())==60
s.pick(0); assert s.labels()==['Loading…']
s.answer('ok','pages','c1',arts(0)); assert s.requests[-1]==('downloads','c0'),s.requests[-1]; s.answer('ok','','',[*arts(1,49),('page','next','Next page','','c200','')])
assert s.nodes[s.find('scroll_view')]['_ringnav_index']==99,s.nodes[s.find('scroll_view')]['_ringnav_index']
s.back(); s.answer('ok','refresh','',SMENU); assert s.requests[-1]==('menu',) and s.labels()==SLABELS; passed()
# In a list drawn with covers a page row is a row of that list: a plain row's height under the cover's, its
# caption centred in the covers' text column.
page_c=covers((art_file('album','al-1'),),[COVERS[0],('page','next','Next page','','c2','')]); page_tx=O['CF_EDGE']+76
assert heights(page_c)==[78,64] and [page_c.get(r+O['W_Y']) for r in page_c.rows()]==[0,78] and len(cover_images(page_c))==1,(heights(page_c),cover_images(page_c))
page_t=page_c.nodes[page_c.rows()[1]]['children'][0]; assert page_c.nodes[page_t]['text']=='Next page' and box(page_c,page_t)==[page_tx,0,375-O['CF_EDGE']-page_tx,64],box(page_c,page_t); passed()
# A page kept holds its own size, its bytes and their NUL: realloc'd before its fields are cut (the mock moves it
# and spoils the old block), not the request's 64 KB.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.resized.clear(); s.answer('ok','pages','c1',arts(0)); s.answer('ok','pages','',arts(1,3))
assert [k[:9] for k in s.resized]==[b'Q2SPOT/1\n']*2 and s.resized[0].endswith(b'\tar-49\tplayartist\n\0') and s.resized[1].endswith(b'\tar-52\tplayartist\n\0'),s.resized
assert s.labels()[1]=='Artist 000' and s.labels()[-2:]==['Artist 052',''],s.labels(); passed()
# An empty last page (offset paging: 50 rows and a cursor, then none) leaves the selection on the last row, not
# past the end where the Loading… row was.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0))
view=s.find('scroll_view'); s.nodes[view]['_ringnav_index']=50; s.answer('ok','pages','',[])
assert s.requests[-1]==('downloads','c1') and len(s.rows())==50 and s.labels()[-2:]==['Artist 049','']
assert s.nodes[view]['_ringnav_index']==49,s.nodes[view]['_ringnav_index']; passed()
# A reload's row comes back once: a user who moved off the Loading… row meanwhile (to row 10), then onto a later
# one (row 100), stays there as its page comes, not pulled on toward the old row (120).
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2)
for k in range(3): s.answer('ok','pages',f'c{k+1}' if k<2 else '',arts(k))
view=s.find('scroll_view'); s.top=s.page; s.status=s.alloc(0x200); s.nodes[view]['_ringnav_index']=120; s.press(80); assert s.hold()==11
s.answer('ok','Playing Artist 120','',[]); s.answer('ok','pages','c1',arts(0)); view=s.find('scroll_view'); assert s.nodes[view]['_ringnav_index']==50
s.nodes[view]['_ringnav_index']=10; s.answer('ok','pages','c2',arts(1)); assert s.nodes[view]['_ringnav_index']==10
s.nodes[view]['_ringnav_index']=100; s.answer('ok','pages','',arts(2)); assert s.nodes[view]['_ringnav_index']==100,s.nodes[view]['_ringnav_index']; passed()
# A first page shorter than the screen (page_list sized its view to it) is rebuilt when the next page comes: a new
# list as tall as the screen allows, the selection kept.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0,2))
view=s.find('scroll_view'); h=s.get(view+O['W_H']); s.nodes[view]['_ringnav_index']=1; s.answer('ok','pages','',arts(1))
new=s.find('scroll_view'); assert new!=view and s.get(new+O['W_H'])>h==3*64 and len(s.rows())==52 and s.nodes[new]['_ringnav_index']==1,(h,s.get(new+O['W_H'])); passed()
# Pages that come while the search box is open (no list under it) are kept and the next asked for; leaving the box
# shows them all, the first row selected, the icon back.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',[('search','','Search','','','')]+arts(0,49))
icon=find_icon(s); title=s.nodes[s.page]['children'][0]
assert icon and len(s.rows())==50 and 'Search' not in s.labels() and s.get(icon+O['W_X'])==302 and s.nodes[icon]['clickable']==1
assert s.get(title+O['W_X'])==73 and s.get(title+O['W_W'])==229 and s.get(icon+O['W_H'])==s.get(title+O['W_H'])  # centred, to the glass's box
s.click(icon); edit=s.find('edit'); assert edit and not s.find('scroll_view')
s.answer('ok','pages','c2',arts(1)); assert s.requests[-1]==('downloads','c1') and not s.find('scroll_view')
s.answer('ok','pages','',arts(2)); assert s.requests[-1]==('downloads','c2') and not s.find('scroll_view')
f,ctx=s.handler(edit,O['EVT_BLUR']); s.call(address=f,args=(ctx,s.event,0,0),gap=0,count=5_000_000); s.advance(0,clear=False)
assert not s.find('edit') and len(s.rows())==149 and s.labels()[-2:]==['Artist 149',''] and s.nodes[s.find('scroll_view')]['_ringnav_index']==0
assert find_icon(s); passed()
# Under Classic (no title bar: the name is in the status bar) the search row stays a row, and opens the box.
s=classic_light_on(classic_light_new(SlskMachine)); s.open(); s.worker(); s.advance(500); s.answer('ok','refresh','',SMENU)
s.pick(2); s.answer('ok','pages','',[('search','','Search','','','')]+arts(0,3))
assert not find_icon(s) and len(s.rows())==4 and 'Search' in s.labels(),s.labels()
s.pick(0); assert s.find('edit') and not s.find('scroll_view'); passed()
# After a taken Search row, a Sort row is the title bar's sort icon left of the glass (stock Songs' s_img_order_navbar,
# addon.c take_sort), the title centred in the icons' box; a tap opens it as its row would. Under Classic it is a list row.
SORTED=[('search','','Search','','',''),('sort','sorts','Sort','','by','')]
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','',SORTED+arts(0,3))
sort=next(w for w in s.nodes[s.page]['children'] if s.nodes[w].get('style')=='s_img_order_navbar'); title=s.nodes[s.page]['children'][0]
assert find_icon(s) and len(s.rows())==3 and 'Sort' not in s.labels() and s.get(sort+O['W_X'])==265 and s.nodes[sort]['clickable']==1
assert s.get(title+O['W_X'])==95 and s.get(title+O['W_W'])==185  # centred, to the sort's ink
s.click(sort); s.answer('ok','','',[]); assert s.requests[-1]==('sorts','by'),s.requests[-1]; passed()  # served on the worker
s=classic_light_on(classic_light_new(SlskMachine)); s.open(); s.worker(); s.advance(500); s.answer('ok','refresh','',SMENU)
s.pick(2); s.answer('ok','pages','',SORTED+arts(0,3))
assert not find_icon(s) and len(s.rows())==5 and 'Sort' in s.labels(),s.labels()
s.pick(1); s.answer('ok','','',[]); assert s.requests[-1]==('sorts','by'),s.requests[-1]; passed()  # served on the worker
# An action sent while a page is on its way takes its place: its reply toasted, the level is asked again from its
# first page (a new list, not appended to the old one) and paged again, its row selected.
s=SlskMachine(); s.open(); s.answer('ok','refresh','',SMENU); s.pick(2); s.answer('ok','pages','c1',arts(0))
view=s.find('scroll_view'); s.top=s.page; s.status=s.alloc(0x200); s.nodes[view]['_ringnav_index']=7; s.press(80); assert s.hold()==11
s.answer('ok','Playing Artist 007','',[]); assert s.requests[-1]==('playartist','ar-7') and s.toasts[-1][3]=='Playing Artist 007',s.requests[-1]
s.answer('ok','pages','c1',arts(0)); assert s.requests[-1]==('downloads',) and len(s.rows())==51 and s.labels()[-2:]==['Loading…','']
s.answer('ok','pages','',arts(1)); view=s.find('scroll_view')
assert s.requests[-1]==('downloads','c1') and len(s.rows())==100 and s.nodes[view]['_ringnav_index']==7; passed()
# Back twice to the menu; Phone Remote shows the QR code page from the add-on's status file.
m.back(); m.answer('ok','refresh','50',[]); m.back(); m.answer('ok','refresh','',SMENU); assert m.labels()==SLABELS
m.files[SSTATE]=bytearray(f'addr=192.168.1.23:8080\ndl=0\nhold=0\nnote=Online as alice\npin=548001\nqr={hexed}\nqrsize=21\n'.encode())
m.pick(0); qp=m.top; assert m.nodes[qp]['name']=='qrcode_page'
assert {'Soulseek','192.168.1.23:8080','548 001','Online as alice','Scan with your',"phone's camera"}<=set(texts(m,qp)),texts(m,qp)
qr=next(w for w in m.nodes if m.nodes[w]['type']=='view' and m.get(w+O['W_PARENT'])==qp and wbox(m,w)==(16,40,186,186))
m.bands.clear(); m.rounded.clear(); m.call(address=HOOKS['widget_on_paint_border'][0],args=(qr,m.canvas,0,0))
mod,off=186//25,(186-186//25*21)//2; want=[]
for y,row in enumerate(code):
    x=0
    while x<21:
        r=0
        while x+r<21 and row[x+r]: r+=1
        if r: want.append((off+x*mod,off+y*mod,r*mod,mod))
        x+=r or 1
assert [b[:4] for b in m.bands]==want and {b[4] for b in m.bands}=={color_t(0)} and m.rounded[0]['rect']==(0,0,186,186),(m.bands[:3],want[:3],m.rounded[:1]); passed()
# Under Classic the page's text is in the theme's face at each label's own size, a note it can't draw in bold.
qn=classic_light_on(classic_light_new(SlskMachine)); qn.open(); qn.worker(); qn.advance(500); qn.answer('ok','refresh','',SMENU)
qn.files[SSTATE]=bytearray(f'addr=192.168.1.23:8080\ndl=0\nhold=0\nnote=Online as alice\npin=548001\nqr={'0'*126}\nqrsize=21\n'.encode()); qn.pick(0)
def qr_fonts(): return {qn.nodes[w]['text']:(qn.nodes[w]['style:normal:font_name'],qn.nodes[w]['style:normal:font_size']) for w in qn.nodes
                        if qn.nodes[w]['type']=='hscroll_label' and qn.nodes[w].get('text') and 'style:normal:font_name' in qn.nodes[w] and window_of_node(qn,w)==qn.top}
assert qr_fonts()=={'Soulseek':('classic-light',16),"Scan with your phone's":('classic-light',19),'camera':('classic-light',19),'or open':('classic-light',16),
    '192.168.1.23:8080':('classic-light',19),'PIN':('classic-light',16),'548 001':('classic-light',24),'Online as alice':('classic-light',16)},qr_fonts()
# ... the page's name in the bar (hidden, as a page_title's), the plate at x 22, screen y 44, each box holding its font; the code whole-pixel in its quiet zone.
qn_labels={qn.nodes[w]['text']:w for w in qn.nodes if qn.nodes[w]['type']=='hscroll_label' and qn.nodes[w].get('text') and window_of_node(qn,w)==qn.top}
qn_title=qn_labels['Soulseek']; assert qn.nodes[qn_title]['visible']==0 and qn.nodes[qn_title]['name']=='_page_title' and qn.get(qn_title+O['W_PARENT'])==qn.top
qn_screen=lambda w: (qn.get(qn.get(w+O['W_PARENT'])+O['W_X'])+signed(qn.get(w+O['W_X'])),qn.get(qn.get(w+O['W_PARENT'])+O['W_Y'])+signed(qn.get(w+O['W_Y'])))
for qn_t,qn_at in (("Scan with your phone's",(200,17)),('camera',(200,38)),('or open',(200,71)),('192.168.1.23:8080',(200,88)),('PIN',(200,119)),('548 001',(200,133)),('Online as alice',(24,213))):
    assert qn_screen(qn_labels[qn_t])==qn_at,(qn_t,qn_screen(qn_labels[qn_t])); assert wbox(qn,qn_labels[qn_t])[3]>=qn.nodes[qn_labels[qn_t]]['style:normal:font_size'],qn_t
assert wbox(qn,qn_labels['Online as alice'])[2]==330
qn_plate=next(w for w in qn.nodes if qn.nodes[w]['type']=='view' and qn.get(w+O['W_PARENT'])==qn.top and wbox(qn,w)==(22,18,166,166))
for qn_n,qn_mod in ((21,6),(25,5),(29,5),(33,4)):
    qn_digits=(qn_n+3)//4; qn.files[SSTATE]=bytearray(f"addr=192.168.1.23:8080\ndl=0\nhold=0\nnote=Online as alice\npin=548001\nqr={'f'*(qn_digits*qn_n)}\nqrsize={qn_n}\n".encode()); qn.advance(1000)
    qn.bands.clear(); qn.rounded.clear(); qn.call(address=HOOKS['widget_on_paint_border'][0],args=(qn_plate,qn.canvas,0,0))
    qn_o=(166-qn_mod*qn_n)//2; assert qn_o>=2*qn_mod and [b[:4] for b in qn.bands]==[(qn_o,qn_o+y*qn_mod,qn_n*qn_mod,qn_mod) for y in range(qn_n)] and [r['rect'] for r in qn.rounded]==[(-1,-1,168,168),(0,0,166,166)] and qn.rounded[1]['radius']==8,(qn_n,qn.bands[:2],qn.rounded)
# ... dark modules on a white plate in both halves: Light Mode's flip doesn't reach a code, and is back on after it.
qn.bands.clear(); qn.rounded.clear(); qn.call(address=HOOKS['widget_on_paint_border'][0],args=(qn_plate,qn.canvas,0,0))
assert {b[4] for b in qn.bands}=={color_t(0)} and qn.rounded[1]['color']==0xffffffff and qn.rounded[0]['color']==0x22000000,(qn.bands[:1],qn.rounded)
assert qn.call(address=payload_syms['ui_ink'],args=(color_t(0),0,0,0),gap=0)&0xffffffff!=color_t(0)
qn.files[SSTATE]=bytearray(f"addr=192.168.1.23:8080\ndl=0\nhold=0\nnote=Online as alice\npin=548001\nqr={'0'*126}\nqrsize=21\n".encode()); qn.advance(1000)
qn.files[SSTATE]=bytearray(f'addr=192.168.1.23:8080\ndl=0\nhold=0\nnote=Привет\npin=548001\nqr={'0'*126}\nqrsize=21\n'.encode()); qn.advance(1000)
assert qr_fonts()['Привет']==('bold',16); qn.destroy(qn.top); passed()
# Classic's T9 on a card app's page, which stays under the bar: the flat dark bar's rows and line in the strip, its chevron and white field, the box in it clear of T9's top; the bar reads Search.
TQ_INK=color_t(0xeeeeee); tq=classic_light_on(classic_light_new(SlskMachine)); tq.open(); tq.worker(); tq.advance(500); tq.answer('ok','refresh','',SMENU); tq.pick(1); tq_edit=tq.find('edit'); tq_win=tq.top
assert wbox(tq,tq_edit)==(72,2,244,27) and sum(wbox(tq,tq_edit)[1::2])<=30 and tq.nodes[tq_edit]['tips']=='Search Soulseek' and tq.nodes[tq_edit]['focused']==1
for tq_state in ('normal','focused','empty','empty_focus'):
    assert tq.nodes[tq_edit][f'style:{tq_state}:bg_color']==0 and tq.nodes[tq_edit][f'style:{tq_state}:round_radius']==0 and tq.nodes[tq_edit][f'style:{tq_state}:font_size']==26 and tq.nodes[tq_edit][f'style:{tq_state}:margin_left']==32 and tq.nodes[tq_edit][f'style:{tq_state}:text_color']&0xffffffff==TQ_INK
tq_title=named(tq,tq_win,'_page_title'); assert tq.nodes[tq_title]['text']=='Search' and tq.nodes[tq_title]['visible']==0
tq_back=next(c for c in tq.nodes[tq_win]['children'] if tq.nodes[c]['type']=='image'); assert wbox(tq,tq_back)==(30,0,40,30)
tq_bg=lambda: (tq.bands.clear(),tq.image_draws.clear(),tq.calls.clear(),tq.call(address=HOOKS['widget_on_paint_background'][0],args=(tq_win,tq.canvas,0,0),gap=0))
tq.word(tq_win+O['W_PARENT'],tq.wm); tq.image_draws=[]; tq_bg(); tq_ramp=[b for b in tq.bands if b[2]==375]
assert [b[:5] for b in tq_ramp]==[(0,0,375,33,color_t(0x1c1c1c)),(0,33,375,1,color_t(0x333333))],tq_ramp[:2]  # its rows one fill: one colour
tq_art=[tq.text(c[2]) for c in tq.calls if c[0]=='widget_load_image']; assert tq_art==['classic_light_kb_back','classic_light_field','classic_light_field_glass'],tq_art
tq_h=next((f,c) for t,f,c in tq.nodes[tq_edit]['handlers'] if t==O['EVT_DESTROY']); tq.call(address=tq_h[0],args=(tq_h[1],tq.event,0,0),gap=0); tq_bg(); assert not tq.bands and not tq.image_draws; passed()  # the box gone, the page its own
# ... the firmware's hints fit the 212 px past the glass at the typed text's 26; a card app's long one, its manifest's 31 characters at most, takes a size of its own in the box, typed text keeping 26. Minimal only takes the hint.
t9_df=TTFont(B/'default.ttf',lazy=True); t9_w=lambda s,px: sum(t9_df['hmtx'][t9_df.getBestCmap()[ord(c)]][0] for c in s)*px/(t9_df['hhea'].ascent-t9_df['hhea'].descent)
for t9_s in ('Search Spotify','Search songs','Search Soulseek'): assert t9_w(t9_s,26)<=212,t9_s
t9_call=lambda t,tips: (lambda p,e: (t.call(address=payload_syms['t9_box'],args=(p,e,t.string(tips),0),gap=0),e)[1])(t.node('window','page'),t.node('edit','edit'))
t9_long='Search for music, artists, album'[:31]; t9_e=t9_call(tq,t9_long); assert tq.nodes[t9_e]['tips']==t9_long and tq.nodes[t9_e]['style:empty:font_size']==tq.nodes[t9_e]['style:empty_focus:font_size']==tq.nodes[t9_e]['style:empty_over:font_size']==17 and tq.nodes[t9_e]['style:focused:font_size']==26
assert t9_w(t9_long,17)<=212 and wbox(tq,t9_e)[3]>=26
t9_e=t9_call(tq,'x'*20); assert tq.nodes[t9_e]['style:empty:font_size']==26; t9_e=t9_call(tq,'x'*21); assert tq.nodes[t9_e]['style:empty:font_size']==25
for t9_n in (45,46,600): t9_e=t9_call(tq,'x'*t9_n); assert tq.nodes[t9_e]['style:empty:font_size']==12,t9_n  # the floor, far past any hint a caller has
t9_m=Machine(); t9_m.config.update(THEME='0'); t9_e=t9_call(t9_m,t9_long); assert t9_m.nodes[t9_e]['tips']==t9_long and 'style:empty:font_size' not in t9_m.nodes[t9_e]; passed()
# ... a hint with no colour of its own: stock's default is the text's, already mapped, which a second flip would make the field's white; one of its own still maps.
tq_ink=TipsMachine(); tq_ink.config={'THEME':'1','LIGHT':'1'}; tq_ink.handlers[int(manifest['patch_symbols']['stock_color_trampoline'],16)]='stock_color'; tq_dark=color_t(0x111111)
assert tq_ink.tips(tq_dark,tq_dark)==tq_dark and tq_ink.tips(color_t(0),tq_dark)!=color_t(0); passed()
# T9's chevron takes the press, before it blurs the box, whose blur would search what's typed: as Return, the box emptied and the keyboard shut. A press elsewhere leaves them.
tb=classic_light_new(SearchMachine); classic_light_on(tb); tb_page=tb.node('window','addon_page'); tb.word(tb_page+O['W_Y'],26); tb.nodes[tb.edit]['name']='q2_edit'; tb.nodes[tb.edit]['text']='a'
tb.call(address=payload_syms['t9_box'],args=(tb_page,tb.edit,0,0),gap=0)
def tb_press(x,y,kind='EVT_POINTER_DOWN'): tb.word(tb.event+O['EVENT_Y'],y); tb.call(x,address=HOOKS['on_wm_tsdown_before_fun'][0],event_type=O[kind],gap=0)
tb_press(200,40); tb_press(50,40,'EVT_POINTER_MOVE_BEFORE'); tb_press(50,60); assert tb.nodes[tb.edit]['text']=='a' and tb.nodes[tb.edit]['focused']==1
tb_press(50,40); assert tb.nodes[tb.edit]['text']=='' and tb.nodes[tb.edit]['focused']==0 and tb.get(tb.im+O['IM_WIDGET'])==0; passed()
tb_h=next((f,c) for t,f,c in tb.nodes[tb.edit]['handlers'] if t==O['EVT_DESTROY']); tb.call(address=tb_h[0],args=(tb_h[1],tb.event,0,0),gap=0); tb.calls=[]; tb_press(50,40); assert not [c for c in tb.calls if c[0]=='widget_to_local']; passed()  # the box gone, no more
# ... Auto Light Mode's turn: the field's ink follows the half in every state.
tu=built_with(SlskMachine,dict(THEME='1',LIGHT='2'))
tu.open(); tu.worker(); tu.advance(500); tu.answer('ok','refresh','',SMENU); tu.pick(1); tu_edit=tu.find('edit'); tu.nodes[tu.wm]={'children':[tu.top]}
tu_inks=lambda: {tu.nodes[tu_edit][f'style:{s}:text_color']&0xffffffff for s in ('normal','focused','disable','error','empty','empty_focus','over','empty_over','changed')}
half_turn(tu,7); assert tu_inks()=={TQ_INK}; half_turn(tu,19); assert tu_inks()=={color_t(0x111111)}
# ... and the box's page in the dark half: the bar's flat strip and the same art.
tu.word(tu.top+O['W_PARENT'],tu.wm); tu.image_draws=[]; tu.bands.clear(); tu.call(address=HOOKS['widget_on_paint_background'][0],args=(tu.top,tu.canvas,0,0),gap=0); tu_ramp=[b for b in tu.bands if b[2]==375]
assert [b[:5] for b in tu_ramp]==[(0,0,375,33,color_t(0x1c1c1c)),(0,33,375,1,color_t(0x333333))],tu_ramp[:2]
assert [tu.text(c[2]) for c in tu.calls if c[0]=='widget_load_image'][-3:]==['classic_light_kb_back','classic_light_field','classic_light_field_glass']
half_turn(tu,7); assert tu_inks()=={TQ_INK}; passed()
# No address (no Wi-Fi): the code hides and the page says so; a second later it follows the file.
m.files[SSTATE]=bytearray(b'dl=0\nhold=0\nnote=Connect the Q2 to Wi-Fi\npin=548001\nqr=\nqrsize=0\n'); m.advance(1000)
assert not m.nodes[qr]['visible'] and 'Connect the Q2 to Wi-Fi' in texts(m,qp),texts(m,qp); m.destroy(qp); m.top=m.page; passed()
# Holding standby off: while the add-on asks (hold=1), each poll resets standby and auto power-off
# (not the screen's); once it stops by itself (its loop's pid gone), it is let go.
m.files[SSTATE]=bytearray(b'addr=x\ndl=1\nhold=1\n'); names=m.poll()
assert ('reset_poweroptions_timer',1,1,0) in [c[:4] for c in m.calls]
m.files[SSTATE]=bytearray(b'addr=x\ndl=0\nhold=0\n'); m.poll(); assert 'reset_poweroptions_timer' not in [c[0] for c in m.calls]
m.files[SPID]=bytearray(b'123'); m.poll(11000); m.files[SSTATE]=bytearray(b'hold=1\n'); m.files.pop(SPID); m.poll(); m.poll()
assert 'reset_poweroptions_timer' not in [c[0] for c in m.calls]; passed()
# USB mode, before stock unmounts the card: the add-on asked to end and waited for (its loop's pid
# file gone), then stock's page; started again once USB mode is over and the card is back.
m=SlskMachine(); m.open(); m.answer('ok','refresh','',SMENU); m.destroy(m.page); m.files[SPID]=bytearray(b'123')
m.on_sleep=lambda: m.files.pop(SPID,None) if m.now>=t0+300 else None; t0=m.now; m.systems=[]
tramp=int(manifest['patch_symbols']['stock_usbmode_trampoline'],16); m.handlers[tramp]='stock_usbmode'; m.u.hook_add(UC_HOOK_CODE,m.hook,begin=tramp,end=tramp)
m.call(address=HOOKS['usbmode_page_init'][0],args=(0x55,0x66,0,0),gap=0,count=5_000_000); m.on_sleep=None
names=[c[0] for c in m.calls]; usb_ends=['kill 123 2>/dev/null || rm -f /tmp/q2-soulseek','killall -q head']  # the app's loop, then a Wi-Fi transfer's upload
assert m.systems==usb_ends and names.index('stock_usbmode')>names.index('sleep_ms') and SPID not in m.files,(m.systems,names[-12:])
m.open_pages={'usbmode_page'}; m.poll(); assert m.systems==usb_ends
m.files['/proc/mounts']=bytearray(b'/dev/mmcblk0p1 /mnt/mmc vfat rw 0 0\n')
m.open_pages=set(); m.poll(); assert m.systems[-1]=='Q2_APP_DIR=/mnt/mmc/.soulseek /bin/sh /mnt/mmc/.soulseek/run'; passed()
# Stock's own USB storage branch (usbmode_page_init, from its g_usbmode test to where Audio and DAC joins it): its unmount
# of the card is ours (CARD_UMOUNTS), tried again while something reads the card, so stock goes on with the card unmounted,
# or read-only and detached under a read that never ends.
class UsbCardMachine(SpotMachine):
    def hook(self,u,address,size,unused):
        if self.handlers.get(address)!='s:system@GLIBC_2.0': return super().hook(u,address,size,unused)
        cmd=self.text(u.reg_read(REGS[0])); self.systems.append(cmd)
        held=cmd==UMOUNT and self.reads>0
        if held: self.reads-=1
        if cmd.startswith('umount ') and not held: self.files['/proc/mounts']=bytearray(b'none /mnt/data ubifs rw 0 0\n')
        self.returns(256 if held else 0,clobber=True)
def usb_card(reads):  # what runs from the page's clean-up to the LUN's nofua, with so many tries' worth of reads open
    q=UsbCardMachine({'/tmp/mmc_add':bytearray(),'/proc/mounts':bytearray(b'/dev/mmcblk4p1 /mnt/mmc vfat rw 0 0\n')})
    q.reads=reads; q.byte(syms['g_usbmode'],0); q.byte(syms['g_usblink_status'],2)
    q.u.reg_write(UC_MIPS_REG_SP,0x7000f000); q.word(0x7000f010,GP); q.u.emu_start(0x546a0c,0x546a68,count=2_000_000)
    assert q.u.reg_read(UC_MIPS_REG_PC)==0x546a68 and b'/mnt/mmc' not in q.files['/proc/mounts']
    assert q.systems[:2]==['rm /tmp/mmc_add -f','sync'] and re.fullmatch(r'echo 1 > .*/lun\.0/nofua',q.systems[-1]),q.systems
    return q.systems[2:-1]
UMOUNT='umount /mnt/mmc'; HELD=[UMOUNT,'killall -q head']  # a try that fails ends an upload begun since the page opened
assert usb_card(0)==[UMOUNT] and usb_card(3)==HELD*3+[UMOUNT]; passed()
usb_held=usb_card(99); assert usb_held[:40]==HELD*20 and usb_held[41].startswith('mount -o remount,ro /mnt/mmc'),usb_held
assert usb_held[42:]==['sync','umount -l /mnt/mmc'],usb_held; passed()
# Stop Streaming Services stops it too.
m.systems=[]; m.files[SPID]=bytearray(b'123'); call_payload(m,'addon_stop'); assert m.systems==['kill 123 2>/dev/null || rm -f /tmp/q2-soulseek']; passed()
# A pid file naming a process of root's (demo's own, say) is only removed.
m.systems=[]; m.files[SPID]=bytearray(b'77'); m.owner['/proc/77']=0; call_payload(m,'addon_stop'); assert m.systems==['rm -f /tmp/q2-soulseek'],m.systems; passed()
# Requests no longer answered while the app may still run (its socket gone, or the app frozen): the
# error page offers Stop Soulseek beside Retry. It ends the app through its loop, which a frozen app
# can't refuse as it could its own stop, toasts and leaves the page; nothing starts it again.
SKILL='kill 123 2>/dev/null || rm -f /tmp/q2-soulseek'
m=slsk_gone(); assert m.labels()==["Soulseek isn't running",'Retry','Stop Soulseek'],m.labels()
m.systems=[]; m.row(1)
assert m.systems==[SKILL] and m.toasts[-1][3]=='Soulseek stopped' and 'navigator_back' in [c[0] for c in m.calls],(m.systems,m.toasts[-1:])
m.close(); m.files.pop(SPID); m.poll(); m.poll(); assert m.systems==[SKILL]; passed()
# Retry there restarts it: its loop asked to end, the page waiting as for a start, and the app started
# again once the loop's pid file is gone; then its rows.
m=slsk_gone(); m.systems=[]; m.row(0); m.worker()
assert m.systems==[SKILL] and m.labels()==['Starting Soulseek…'],(m.systems,m.labels())
m.poll(); assert m.systems==[SKILL]  # the old loop still there
m.files.pop(SPID); m.poll(); assert m.systems==[SKILL,'Q2_APP_DIR=/mnt/mmc/.soulseek /bin/sh /mnt/mmc/.soulseek/run'],m.systems
m.advance(500); m.answer('ok','refresh','',SMENU); assert m.labels()==SLABELS,m.labels(); passed()
# A level loading for 3 s (a frozen app holding the request, which gives up at 15 s) shows Stop
# Soulseek under Loading….
m=SlskMachine(); m.open(); m.answer('ok','refresh','',SMENU); m.files[SPID]=bytearray(b'123'); m.pick(2)
assert m.labels()==['Loading…']; m.advance(2900); assert m.labels()==['Loading…']
m.advance(400); assert m.labels()==['Loading…','Stop Soulseek'],m.labels()  # the page's next 250 ms tick
m.systems=[]; m.row(0); assert m.systems==[SKILL] and m.toasts[-1][3]=='Soulseek stopped' and 'navigator_back' in [c[0] for c in m.calls]
m.close(); passed()
# An app that stopped by itself is started again by its page's next ask, the level on show kept (addon.c
# revive). One that doesn't come back has nothing to stop: Retry alone, which starts it.
m=SlskMachine(); m.open(); m.answer('ok','refresh','',SMENU); m.serve=None; m.systems=[]; m.advance(10000); m.poll(); m.worker()
assert m.systems==['Q2_APP_DIR=/mnt/mmc/.soulseek /bin/sh /mnt/mmc/.soulseek/run'] and m.labels()==SLABELS,(m.systems,m.labels())
m.advance(10000); m.poll(); m.worker(); assert m.systems==['Q2_APP_DIR=/mnt/mmc/.soulseek /bin/sh /mnt/mmc/.soulseek/run'],m.systems
assert m.labels()==["Soulseek isn't running",'Retry'],m.labels()
m.systems=[]; m.row(0); assert m.systems==['Q2_APP_DIR=/mnt/mmc/.soulseek /bin/sh /mnt/mmc/.soulseek/run'],m.systems; m.close(); passed()
