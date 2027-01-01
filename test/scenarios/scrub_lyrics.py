"""The scrub and its commits, Enlarged Album Art, the lyrics page and Centred Now Playing."""
from q2emu import *

# Stock's play-state glyph is Modern's alone, its album label Classic's and Modern's (np_theme): opaque there, hidden in Minimal.
for theme,op in (('0',[0,0]),('1',[0,255]),('2',[255,255])):
    CONFIG.clear(); CONFIG.update(THEME=theme); q=QueueMachine(queue=3,pos=1); q.handlers[playing+12]='stock_playing'
    glyph,album=q.node('image','img_playstate'),q.node('label','label_ipod_album')
    for w in (glyph,album): q.byte(w+0x34,0x80)
    win=q.node('window','playing_page',[q.node('slider','slider_play',max=225,value=100,bar_size=4),glyph,album])
    q.word(win+O['W_PARENT'],q.wm); q.top=win
    assert q.call(address=playing,args=(win,7,0,0),gap=0)==0
    assert [q.u.mem_read(w+0x34,1)[0] for w in (glyph,album)]==op,theme
passed()

# Scrub: a double centre press toggles it; the wheel then moves a target of SCRUB_STEP
# seconds times the ramp, previewed on the slider and both labels however far apart the ticks,
# and committed once through player_seek_time (track seconds) when the scrub ends. Stock's page
# timer stops meanwhile.
CONFIG.clear()
def ended(m,seeks,label=''):  # the scrub is over: fill, stock timer and the wheel's volume are back
    assert m.seeks==seeks and m.starts==[m.win], (label,m.seeks,m.starts)
    assert m.nodes[m.slider][FG]==FILL_HI and not m.timers and m.call()==0 and not did(m,'player_seek_time'), label
m=scrub_page(); centre(m)
assert did(m,'playing_timer_clear')==[m.win] and m.nodes[m.slider][FG]==-1 and not m.screens; passed()
# Ticks a second apart, each preview at once and none seeks.
assert step(m)==11 and m.nodes[m.slider]['value']==105 and m.nodes[m.elapsed]['text']=='1:45'
assert m.nodes[m.remain]['text']=='-2:00'
assert step(m,gap=1500)==11 and m.nodes[m.slider]['value']==110 and m.nodes[m.elapsed]['text']=='1:50'
assert m.nodes[m.remain]['text']=='-1:55'
step(m,O['SCRUB_MS']-100,wait=True); assert m.seeks==[] and m.nodes[m.slider]['value']==110; passed()
# A spin ramps the step as in a long list and still only previews.
for _ in range(12): assert step(m,gap=20)==11
assert m.nodes[m.slider]['value']-110>12*O['SCRUB_STEP'] and m.seeks==[]; passed()
# The target stops at both ends while the wheel keeps turning; it reverses at once.
for key,end in ((O['KEY_NEXT'],225),(O['KEY_PREV'],0)):
    for _ in range(40): step(m,key,gap=20)
    assert m.nodes[m.slider]['value']==end and m.seeks==[]
assert step(m,gap=300)==11 and m.nodes[m.slider]['value']==5 and m.seeks==[]; passed()
# Centre commits the target once; nothing seeks afterwards.
centre(m,50); step(m,O['SCRUB_MS'],wait=True); ended(m,[5]); passed()
# Classic: the scrub's cue, an iPod's: a diamond in the ink (the dark half's white) NP_SCRUB_MARK each side of its
# middle row and column, at the fill's end on the bar's gloss, inside its 1 px edge lines; kept inside the bar at
# either end; gone once the scrub ends. The volume's bar over the page never has it.
CONFIG.clear(); CONFIG.update(THEME='1',LIGHT='0')
def cue(m):  # the slider's paint: the ink's rows
    m.bands.clear(); m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.slider,m.canvas,0,0),gap=0)
    return [b[:4] for b in m.bands if b[4]==color_t(0xffffff)]
m=scrub_page()
for k,v in zip(('W_X','W_Y','W_W','W_H'),(66,233,243,44)): m.word(m.slider+O[k],v)  # fitted to the 3:45 track (ipod_times)
assert cue(m)==[]; centre(m); assert cue(m)==diamond(243*100//225),cue(m)
d=diamond(243*100//225); assert d[0][1]==(44-O['NP_BAR_IPOD'])//2+1 and d[-1][1]==(44-O['NP_BAR_IPOD'])//2+O['NP_BAR_IPOD']-3
for key,x in ((O['KEY_PREV'],O['NP_SCRUB_MARK']),(O['KEY_NEXT'],242-O['NP_SCRUB_MARK'])):
    for _ in range(40): step(m,key,gap=20)
    assert cue(m)==diamond(x),(key,cue(m))
centre(m,50); step(m,O['SCRUB_MS'],wait=True); assert cue(m)==[]; passed()
CONFIG.clear()
# Paused (mclGetPlayStatus 3), the seek alone, in file seconds (a CUE track's start added), not
# player_seek_time, which resumes the track: the player's second stands still until Play, the bar
# keeps the target and stock's timer stays off until it plays; playing, SETTLE_PLAY_MS without
# reaching it gives the bar back to stock's timer.
PLAY_STATUS=0xa55cc4
m=scrub_page(); m.handlers.pop(syms['mclGetPlayStatus']); m.word(PLAY_STATUS,3); centre(m); step(m)
m.word(m.items(m.get(syms['mcl_pdeqplaylist']))[1]+O['REC_CUE_START'],30); centre(m,50)
assert did(m,'mclSetSeek')==[135] and not m.seeks and not did(m,'mclSetResume') and not did(m,'stock_press_stamp')  # Play waits, in dac_resume
step(m,O['SCRUB_MS']+5000,wait=True); assert not m.seeks and not m.starts and m.nodes[m.slider]['value']==105
m.word(m.event+O['EVENT_Y'],0)  # call's key is EVENT_X: a touch right of the slider
m.call(374,address=HOOKS['on_wm_tsdown_before_fun'][0],event_type=O['EVT_POINTER_DOWN'])
assert not m.starts and m.nodes[m.slider]['value']==105 and m.timers
m.word(PLAY_STATUS,2); step(m,1000,wait=True); assert not m.starts
step(m,1500,wait=True); assert m.starts==[m.win] and not m.timers; passed()
# Leaving and reopening Now Playing, still paused on that track and second, puts the bar back on
# the paused seek's target and waits for it again, so a new scrub starts from it; resumed (the
# second moved), the bar is stock's.
def reopen(m):
    f,ctx=m.handler(m.win,O['EVT_DESTROY']); step(m,address=f,args=(ctx,m.event,0,0),gap=0)
    m.starts=[]; m.calls.clear(); scrub_page(m=m); keep(m)
m=scrub_page(); m.handlers.pop(syms['mclGetPlayStatus']); m.word(PLAY_STATUS,3); m.playtime=100
centre(m); step(m); centre(m,50); assert did(m,'mclSetSeek')==[105]
reopen(m); assert m.nodes[m.slider]['value']==105 and m.nodes[m.elapsed]['text']=='1:45'
assert did(m,'playing_timer_clear')==[m.win]; step(m,5000,wait=True); assert not m.starts
centre(m); step(m); assert m.nodes[m.slider]['value']==110; passed()
centre(m,50); m.playtime=111; reopen(m); assert m.nodes[m.slider]['value']==111 and m.starts==[]
m.playtime=100; reopen(m); assert m.nodes[m.slider]['value']==100; passed()
# A window closing over the page (the lock screen, the volume's): stock's foreground handler (0x541510) puts the
# bar on the player's second and restarts its timer; its hook then shows the paused seek's target again and clears
# the timer, so a new scrub starts from the target.
front=HOOKS['playing_page_resume_timer'][0]
m=scrub_page(); m.handlers.pop(syms['mclGetPlayStatus']); m.word(PLAY_STATUS,3); m.playtime=100; m.handlers[front+12]='stock_np_front'
centre(m); step(m); centre(m,50); assert did(m,'mclSetSeek')==[105]
m.nodes[m.slider]['value']=100; m.nodes[m.elapsed]['text']='1:40'; step(m,address=front,args=(m.win,m.event,0,0),gap=0)
assert [c[:2] for c in m.calls if c[0] in ('stock_np_front','playing_timer_clear')]==[('stock_np_front',m.win),('playing_timer_clear',m.win)]
assert m.nodes[m.slider]['value']==105 and m.nodes[m.elapsed]['text']=='1:45'
centre(m); step(m); assert m.nodes[m.slider]['value']==110; passed()
# SCRUB_MS without input commits once and gives the wheel back to the volume, not a tick sooner.
m=scrub_page(); centre(m); step(m)
step(m,O['SCRUB_MS']-1,wait=True); assert m.seeks==[] and not m.starts
step(m,1,wait=True); assert m.seeks==[105] and not m.starts  # settle_poll restarts it
step(m,O['SCRUB_MS'],wait=True); ended(m,[105]); assert m.nodes[m.slider]['value']==105; passed()
# Reversal: the target is where the wheel left it, committed once.
m=scrub_page(); centre(m); step(m); step(m); step(m,O['KEY_PREV'])
assert m.nodes[m.slider]['value']==105; centre(m,50); step(m,O['SCRUB_MS'],wait=True); ended(m,[105]); passed()
# No movement, including turning against an end, seeks nothing on any exit.
for end in ('centre','timeout','bound'):
    m=scrub_page(value=225 if end=='bound' else 100); centre(m)
    if end=='bound': assert step(m)==11 and m.nodes[m.slider]['value']==225
    if end=='timeout': step(m,O['SCRUB_MS'],wait=True)
    else: centre(m,50)
    ended(m,[],end); passed()
# Another double press, Return (swallowed) and touch each end it, committing the target once.
for end in ('centre','return','touch'):
    m=scrub_page(); centre(m); step(m)
    if end=='centre': centre(m,50)
    elif end=='return': assert step(m,O['KEY_RETURN'],gap=50)==11
    else: step(m,address=HOOKS['on_wm_tsdown_before_fun'][0],event_type=O['EVT_POINTER_DOWN'],gap=50)
    step(m,O['SCRUB_MS'],wait=True); ended(m,[105],end); passed()
# A single press turns the screen off DOUBLE_CLICK_MS later, not a millisecond sooner, and
# leaves no toggle behind.
m=scrub_page()
assert Machine.release(m)==11; m.advance(DC-1,clear=False); assert not m.screens
m.advance(1,clear=False); assert m.screens==[0] and not m.u.mem_read(syms['g_backlight_status'],1)[0]
keep(m); m.byte(syms['g_backlight_status'],1); step(m,1000+O['SCRUB_MS'],wait=True)
assert m.seeks==[] and not did(m,'playing_timer_clear') and not m.timers and m.call()==0; passed()
# Scrubbing, a single press commits at once and the screen stays on; a second as quick (a
# double press) is swallowed too.
for presses in (1,2):
    m=scrub_page(); centre(m); step(m)
    assert step(m,O['KEY_CENTER'])==11 and m.seeks==[105] and not m.starts  # settle_poll restarts it
    if presses==2: assert step(m,O['KEY_CENTER'],gap=100)==11
    step(m,DC+O['SCRUB_MS'],wait=True); assert not m.screens and m.u.mem_read(syms['g_backlight_status'],1)[0]
    ended(m,[105],presses); passed()
# Single Press Scrub (IPOD SCRUBSINGLE=1) swaps them: a single press starts the scrub DOUBLE_CLICK_MS
# later, a double press turns the screen off as on the lists. One press still ends a scrub, and a press
# after an overdue first ends the scrub that first one started instead of reaching stock.
CONFIG['SCRUBSINGLE']='1'
m=scrub_page()
assert m.call(O['KEY_CENTER'])==11; m.advance(DC-1,clear=False); assert not did(m,'playing_timer_clear')
m.advance(1,clear=False); assert did(m,'playing_timer_clear')==[m.win] and m.nodes[m.slider][FG]==-1 and not m.screens
keep(m); assert step(m)==11 and m.nodes[m.slider]['value']==105
assert step(m,O['KEY_CENTER'])==11 and m.seeks==[105]
step(m,DC+O['SCRUB_MS'],wait=True); assert not m.screens; ended(m,[105]); passed()
m=scrub_page()
assert m.call(O['KEY_CENTER'])==11 and m.call(O['KEY_CENTER'],gap=100,clear=False)==11 and m.screens==[0]
m.advance(DC,clear=False); assert m.screens==[0] and not did(m,'playing_timer_clear') and not m.timers; passed()
m=scrub_page(); assert m.call(O['KEY_CENTER'])==11; m.now+=DC+1
assert m.call(O['KEY_CENTER'],gap=0,clear=False)==11 and did(m,'playing_timer_clear')==[m.win] and not m.screens
keep(m); ended(m,[]); passed()
del CONFIG['SCRUBSINGLE']
# Centre over the volume's band on Now Playing is Now Playing's either way: starting the scrub closes
# the dialog, so the wheel scrubs; without Single Press Scrub a single press still turns the screen off.
for one in (1,0):
    if one: CONFIG['SCRUBSINGLE']='1'
    m=scrub_page(); vol_up(m)
    if one: assert m.call(O['KEY_CENTER'])==11 and not m.screens; m.advance(DC,clear=False)
    else: centre(m)
    assert did(m,'window_close')==[m.dlg] and m.top==m.win and did(m,'playing_timer_clear')==[m.win] and not m.screens
    keep(m); assert step(m)==11 and m.nodes[m.slider]['value']==105 and step(m,O['KEY_CENTER'])==11
    step(m,DC+O['SCRUB_MS'],wait=True); assert not m.screens; ended(m,[105],one); passed()
    CONFIG.pop('SCRUBSINGLE',None)
m=scrub_page(); vol_up(m); assert m.call(O['KEY_CENTER'])==11 and not m.screens
m.advance(DC,clear=False); assert m.screens==[0] and not did(m,'window_close'); passed()
# A tick between the press and its DOUBLE_CLICK_MS stays the volume's and keeps the press, as on the
# bare page: the scrub still starts (closing the dialog) or the screen still turns off.
for one in (1,0):
    if one: CONFIG['SCRUBSINGLE']='1'
    m=scrub_page(); vol_up(m); assert m.call(O['KEY_CENTER'])==11 and m.call(gap=100,clear=False)==0
    m.advance(DC,clear=False)
    if one: assert did(m,'window_close')==[m.dlg] and did(m,'playing_timer_clear')==[m.win] and not m.screens
    else: assert m.screens==[0] and not did(m,'window_close')
    passed(); CONFIG.pop('SCRUBSINGLE',None)
# With Single Press Scrub a double press over the band turns the screen off and leaves the dialog.
CONFIG['SCRUBSINGLE']='1'
m=scrub_page(); vol_up(m)
assert m.call(O['KEY_CENTER'])==11 and m.call(O['KEY_CENTER'],gap=100,clear=False)==11 and m.screens==[0]
m.advance(DC,clear=False); assert m.screens==[0] and not did(m,'window_close') and not did(m,'playing_timer_clear'); passed()
del CONFIG['SCRUBSINGLE']
# Not directly over Now Playing (the panel), Centre is stock's at once and nothing closes.
m=scrub_page(); vol_up(m); other=m.node('window','home_page'); m.word(other+O['W_PARENT'],m.wm)
m.nodes[m.wm]['children']=[m.win,other,m.dlg]; assert m.call(O['KEY_CENTER'])==0
m.advance(DC,clear=False); assert not did(m,'window_close') and not did(m,'playing_timer_clear') and not m.screens; passed()
# Another window on top ends it with the one commit; the page's destruction drops the target and
# keeps the timer off.
m=scrub_page(); centre(m); step(m)
m.top=m.node('window','home_page'); step(m); assert m.seeks==[105] and not m.starts
step(m,O['SCRUB_MS'],wait=True); assert m.seeks==[105] and m.starts==[m.win] and not m.timers; passed()
m=scrub_page(); centre(m); step(m)
f,ctx=m.handler(m.win,O['EVT_DESTROY']); step(m,address=f,args=(ctx,m.event,0,0),gap=0)
assert m.seeks==[] and not m.starts and not m.timers; passed()
# A track change since the scrub began drops the target: the next tick (without moving it), the
# timeout or an exit each end the scrub without seeking.
for end in ('tick','timeout','return'):
    m=scrub_page(); centre(m); step(m); m.word(O['MCL_POS'],2)
    if end=='tick': assert step(m)==11 and m.nodes[m.slider]['value']==105
    elif end=='timeout': step(m,O['SCRUB_MS'],wait=True)
    else: assert step(m,O['KEY_RETURN'],gap=50)==11
    ended(m,[],end); passed()
# The lyrics page (slide value 1) with lyrics, on stock's rows, which the page keeps when it has no
# memory for its table (lyrics.c; its own rows below). Each UI loop pass (ringnav_sleep) takes the wheel
# raw (wheel_raw: nothing ticks) and glides scroll_lrc by its travel, a pixel at a time: a tick's
# 28 units at 50% are a 20 px row, eased in over the passes, within the content padded to a row
# top. Stock's timer keeps the bar going, but its follow leaves lyrics the wheel moved where they
# are until the slide_view leaves the lyrics page or another song starts, at the top. Let go, the
# wheel snaps them to the nearest row top; until then a finger stays on it (wheel_held). Another
# page, no lyrics, another window, the screen off or a finger on the screen gives the wheel back
# to its ticks and the volume.
def lyric_page(page=1,size=9,lines=len(LYRIC_ROWS),config=None):  # stock's rows: no memory for the page's table
    m=scrub_page(); m.mock('calloc@GLIBC_2.0','pthread_mutex_lock@GLIBC_2.0','pthread_mutex_unlock@GLIBC_2.0')
    m.fail_calloc=True  # preserve this fixture's allocation-failure path with scope's allocator mock
    m.word(0xa3f8d4,0x1000010); m.handlers[0x1000010]='free'  # free's GOT slot, as Coverflow's
    m.lyric_size=size; m.handlers[sleep_hook+12]='stock_sleep'; m.config.update(config or {})
    rows=[m.node('label') for _ in range(lines)]
    for i,r in enumerate(rows): m.word(r+O['W_Y'],sum(LYRIC_ROWS[:i])); m.word(r+O['W_H'],LYRIC_ROWS[i])
    m.lrc=m.node('scroll_view','scroll_lrc',rows)
    m.word(m.lrc+O['W_H'],178); m.word(m.lrc+O['VIEW_CONTENT_H'],sum(LYRIC_ROWS))
    m.slide=m.node('slide_view','slide_view',[m.lrc],value=page)
    m.nodes[m.win]['children'].append(m.slide)
    assert m.call(address=playing,args=(m.win,7,0,0),gap=0)==0; m.calls=[]
    m.word(payload_syms['wheel_held'],1)
    return m
def y(m): return m.get(m.lrc+O['SCROLL_Y'])
def raw(m): return m.get(payload_syms['wheel_raw'])
def loop(m,travel=None,ms=8):  # a UI loop pass ms on, the wheel turned travel raw units since the last
    if travel is not None: m.word(payload_syms['wheel_travel'],travel&0xffffffff)
    n=len(m.calls); m.advance(ms,clear=False); m.call(address=sleep_hook,args=(0x1234,0,0,0),gap=0,clear=False)
    for name,seen in (('player_seek_time','seeks'),('playing_timer_start','starts')):
        setattr(m,seen,getattr(m,seen,[])+[c[1] for c in m.calls[n:] if c[0]==name])
    return y(m)
def settle(m,n=60): return [loop(m) for _ in range(n)]
def follow(m,to): m.call(address=payload_syms['ringnav_lyric_follow'],args=(m.lrc,0,to,10),gap=0,clear=False); return y(m)
def hold(m): loop(m,-56); loop(m,56); settle(m)  # LYRIC_PUSH_DETENTS turned there and back: held at the top
for kw in ({'page':0},{'size':0},{'lines':0}):
    m=lyric_page(**kw); loop(m); assert raw(m)==0 and m.get(payload_syms['wheel_travel'])==0
    assert m.call()==0 and not did(m,'playing_timer_clear'),kw; passed()
# Enlarged Album Art (#153): off the art page each pass holds stock's countdown full, so the art never
# opens there; on the art page it runs.
for page,left in ((1,O['BC_IDLE_FULL']),(0,3)):
    m=lyric_page(page=page); m.byte(O['BC_IDLE'],3); loop(m); assert m.u.mem_read(O['BC_IDLE'],1)[0]==left,page
passed()
# Smart Awake (#57), a song playing, holds the screen on the lyrics page and over the full-screen
# art; the art page, or paused, times out as usual.
def awake(page,art=False,status=2):
    CONFIG['KEEPLIT']='1'; m=lyric_page(page=page); del CONFIG['KEEPLIT']; m.handlers.pop(syms['mclGetPlayStatus'],None); m.word(PLAY_STATUS,status)
    if art:
        bw=m.node('window','bigcover_page'); m.handlers[HOOKS['bigcover_page_init'][0]+12]='stock_bigcover'
        m.call(address=HOOKS['bigcover_page_init'][0],args=(bw,7,0,0),gap=0); m.top=bw
    m.advance(1000); m.calls=[]; loop(m); return ('reset_poweroptions_timer',1,1,1) in [c[:4] for c in m.calls]
assert awake(1) and awake(0,art=True) and not awake(0) and not awake(0,art=True,status=3); passed()
# Following, a lone tick meets a list end's resistance: it nudges them BUMP_PX while the finger
# stays, and they spring back on release, still following; slower ticks only nudge again.
m=lyric_page(); assert loop(m)==0 and raw(m)==1; m.calls=[]
loop(m,-28); assert settle(m)[-1]==O['BUMP_PX'] and follow(m,0)==O['BUMP_PX']
assert ('reset_poweroptions_timer',1,1,1) in [c[:4] for c in m.calls]  # the screen stays on
m.word(payload_syms['wheel_held'],0); assert settle(m)[-1]==0; m.word(payload_syms['wheel_held'],1)
follow(m,20); assert settle(m)[-1]==20; m.advance(O['LYRIC_PUSH_MS'])
loop(m,28); assert settle(m)[-1]==20-O['BUMP_PX'] and follow(m,20)==20-O['BUMP_PX']; passed()
# A second tick within LYRIC_PUSH_MS takes over, from the nudge; let go, it snaps and stays.
m=lyric_page(); loop(m); loop(m,-28); m.advance(500); loop(m,-28)
assert settle(m)[-1]==26; m.word(payload_syms['wheel_held'],0); assert settle(m)[-1]==20 and follow(m,0)==20; passed()
# Clockwise (x falling) scrolls down: a tick's travel glides one row, never a jump, slowing in.
m=lyric_page(); assert loop(m)==0 and raw(m)==1; hold(m); m.calls=[]
ys=[loop(m,-28)]+settle(m); steps=[b-a for a,b in zip([0]+ys,ys)]
assert ys[-1]==20 and 0<ys[0]<5 and all(0<=s<=4 for s in steps) and steps[-1]==0,ys
assert ('reset_poweroptions_timer',1,1,1) in [c[:4] for c in m.calls]  # the screen stays on
assert not did(m,'playing_timer_clear') and not did(m,'sleep_ms'); passed()  # nor does the loop idle
# A pixel's worth moves a pixel, fractions carried: three single units are 34/16 px.
for _ in range(3): loop(m,-1)
settle(m); assert y(m)==22; passed()
# A spin keeps gliding and stops at the padded end, a row top: 110 + 178, not 275 - 178 = 97.
for _ in range(60): loop(m,-12)
assert settle(m)[-1]==110 and m.get(m.lrc+O['VIEW_CONTENT_H'])==288; passed()
# Anticlockwise back up, to the top.
for _ in range(60): loop(m,12)
assert settle(m)[-1]==0; passed()
# Wheel Sensitivity sets the travel per row as per tick: 14 units at 100%.
m=lyric_page(config={'WHEELSENSITIVITY':'100'}); loop(m); hold(m); loop(m,-14); assert settle(m)[-1]==20; passed()
# Held: stock's follow leaves them, also after SCRUB_MS, while the bar keeps going.
m=lyric_page(); loop(m); loop(m,-56); settle(m); assert y(m)==40
assert follow(m,0)==40; m.advance(O['SCRUB_MS']+1000); assert settle(m)[-1]==40 and follow(m,0)==40
assert not did(m,'playing_timer_clear') and not m.starts; passed()
# Swiped away and back, the hold stays: the follow leaves them, hidden or shown.
m.nodes[m.slide]['value']=0; loop(m); assert raw(m)==0 and follow(m,70)==40
m.nodes[m.slide]['value']=1; loop(m); assert raw(m)==1 and follow(m,90)==40 and settle(m)[-1]==40; passed()
# Now Playing gone and opened again, the hold is gone: the follow moves them.
f,ctx=m.handler(m.win,O['EVT_DESTROY']); step(m,address=f,args=(ctx,m.event,0,0),gap=0)
scrub_page(m=m); m.nodes[m.win]['children'].append(m.slide); loop(m); follow(m,90); assert settle(m)[-1]==90; passed()
# Another Now Playing opened before this one goes (np_gone leaves a page it replaces alone): the hold is gone too.
m=lyric_page(); loop(m); loop(m,-56); settle(m); assert follow(m,0)==40
scrub_page(m=m); m.nodes[m.win]['children'].append(m.slide); loop(m); follow(m,90); assert settle(m)[-1]==90; passed()
# Another song starts at the top, on the page or off it, the hold gone: its follow glides to its line.
for off in (0,1):
    m=lyric_page(); loop(m); loop(m,-56); settle(m); assert follow(m,0)==40
    if off: m.top=m.node('window','home_page')
    m.word(O['MCL_POS'],2); assert loop(m)==0; m.top=m.win; loop(m)
    follow(m,20); assert settle(m)[-1]==20; passed()
# The same song (its queue place and file) leaves them where they are.
m=lyric_page(); loop(m); loop(m,-56); settle(m); m.word(O['MCL_POS'],1); assert loop(m)==40 and follow(m,0)==40; passed()
# The page's row rebuild (LYRIC_ROWS, stock's mocked) keeps the same song's place; another song's
# rows start at the top whatever moved the view since, and drop the hold.
def rows(m): m.call(address=payload_syms['ringnav_lyric_rows'],args=(m.win,0,0,0),gap=0,clear=False); return y(m)
m=lyric_page(); m.handlers[0x53f19c]='stock_lyric_rows'; loop(m); loop(m,-56); settle(m)
assert rows(m)==40 and follow(m,0)==40; passed()
m.word(O['MCL_POS'],2); m.word(m.lrc+O['SCROLL_Y'],60); assert rows(m)==0 and loop(m)==0
follow(m,20); assert settle(m)[-1]==20; passed()  # the follow is back
# A swipe that brings the lyrics in holds nothing, even while something else moves them (stock's
# scroll animation, ending after the screen comes on); a finger that lands on them stops that.
m=lyric_page(page=0); loop(m); m.pressed=1; loop(m); m.nodes[m.slide]['value']=1; loop(m)
m.word(m.lrc+O['SCROLL_Y'],60); loop(m); m.pressed=0; loop(m); follow(m,0); assert settle(m)[-1]==0; passed()
m=lyric_page(); loop(m); a=m.alloc(0x80); m.word(m.lrc+O['VIEW_ANIMATOR'],a); m.pressed=1; loop(m)
assert m.get(m.lrc+O['VIEW_ANIMATOR'])==0 and ('widget_animator_destroy',a) in [c[:2] for c in m.calls]; passed()
# The report: scroll, swipe away, screen off, next song, screen on, swipe back: the new song's top.
m=lyric_page(); m.handlers[0x53f19c]='stock_lyric_rows'; loop(m); loop(m,-56); settle(m)
m.nodes[m.slide]['value']=0; loop(m); assert follow(m,20)==40  # off the page, still held
m.byte(syms['g_backlight_status'],0); loop(m); m.word(O['MCL_POS'],2); assert loop(m)==0
m.word(m.lrc+O['SCROLL_Y'],60); assert rows(m)==0  # a stale follow, then the new song's rows
m.byte(syms['g_backlight_status'],1); loop(m); m.pressed=1; loop(m); m.nodes[m.slide]['value']=1; loop(m)
m.word(m.lrc+O['SCROLL_Y'],20); loop(m); m.pressed=0; loop(m)
follow(m,0); assert settle(m)[-1]==0; passed()
# Let go, the wheel snaps them to the nearest row top, down or up, gliding; held, they stay.
m=lyric_page(); loop(m); hold(m); loop(m,-36); assert settle(m,200)[-1]==26  # tops 0 20 70: 26 is nearer 20
m.word(payload_syms['wheel_held'],0); ys=settle(m); assert ys[-1]==20 and ys[0]>20,ys
m.word(payload_syms['wheel_held'],1); loop(m,-50); assert settle(m)[-1]==56  # nearer 70
m.word(payload_syms['wheel_held'],0); assert settle(m)[-1]==70 and follow(m,0)==70; passed()  # still held
# Let go during the glide, it snaps from the glide's target; a still finger let go moves nothing.
m=lyric_page(); loop(m); hold(m); loop(m,-36); m.word(payload_syms['wheel_held'],0); assert settle(m)[-1]==20
m.word(payload_syms['wheel_held'],1); m.word(m.lrc+O['SCROLL_Y'],30); loop(m); m.word(payload_syms['wheel_held'],0)
assert settle(m)[-1]==30; passed()  # not the wheel's doing: no snap
# Another window, the screen off, a finger down or no lyrics hand the wheel back to the ticks,
# dropping travel from before; on the page again the wheel is the lyrics' once more.
def back(m): m.top=m.win
def dark(m,on=0): m.byte(syms['g_backlight_status'],on)
def touch(m,on=1): m.pressed=on
def no_lyrics(m,on=0): m.lyric_size=9 if on else 0
for off,on in ((to_other,back),(dark,lambda m: dark(m,1)),(touch,lambda m: touch(m,0)),(no_lyrics,lambda m: no_lyrics(m,1))):
    m=lyric_page(); loop(m); assert raw(m)==1
    off(m); loop(m,-28); settle(m); assert raw(m)==0 and y(m)==0,off
    m.word(payload_syms['wheel_travel'],-99&0xffffffff); on(m); loop(m); assert raw(m)==1 and settle(m)[-1]==0,off
    hold(m); loop(m,-28); assert settle(m)[-1]==20,off; passed()
# A finger that drags them holds them as the wheel does; the follow waits while it is down. A tap
# that moves nothing holds nothing.
m=lyric_page(); loop(m); m.pressed=1; loop(m); m.word(m.lrc+O['SCROLL_Y'],40)
assert follow(m,0)==40; m.pressed=0; loop(m); assert follow(m,0)==40 and settle(m)[-1]==40; passed()
m=lyric_page(); loop(m); m.pressed=1; loop(m); m.pressed=0; loop(m); follow(m,20); assert settle(m)[-1]==20; passed()
m=lyric_page(); loop(m); m.top=m.node('window','home_page'); m.pressed=1; loop(m); m.word(m.lrc+O['SCROLL_Y'],40)
m.pressed=0; loop(m); m.top=m.win; loop(m); follow(m,0); assert settle(m)[-1]==0; passed()  # another window's touch
# A tick (before a pass took the wheel raw) glides to the next or previous row's top, quick ticks
# adding up from the glide's target, ahead of scrub and the volume.
m=lyric_page()
assert step(m)==11 and y(m)==0 and settle(m)[-1]==20
ys=[]
for _ in range(5): assert step(m,gap=200)==11; ys.append(settle(m)[-1])
assert ys==[70,90,110,110,110],ys
for _ in range(3): assert step(m,O['KEY_PREV'],gap=200)==11
assert settle(m)[-1]==20 and not did(m,'playing_timer_clear') and not m.starts and follow(m,0)==20; passed()
# A scrub on the lyrics page has the wheel: the next pass gives it up, a tick moves the target and
# leaves the lyrics, and the end commits once; then the lyrics have the wheel again.
m=lyric_page(); centre(m); m.nodes[m.slide]['value']=0; step(m); m.nodes[m.slide]['value']=1
loop(m); assert raw(m)==0
assert step(m)==11 and not m.seeks and y(m)==0,m.seeks
step(m,O['SCRUB_MS'],wait=True); assert m.seeks==[110],m.seeks
loop(m); assert raw(m)==1; passed()
# The scrub's own touch end (np_cancel) keeps the hold; the page's destruction drops it and the
# wheel's raw travel.
m=lyric_page(); loop(m); hold(m); loop(m,-28); settle(m)
step(m,address=HOOKS['on_wm_tsdown_before_fun'][0],event_type=O['EVT_POINTER_DOWN'],gap=50)
assert follow(m,0)==20 and not m.starts and not m.timers; passed()
f,ctx=m.handler(m.win,O['EVT_DESTROY']); step(m,address=f,args=(ctx,m.event,0,0),gap=0)
loop(m); assert raw(m)==0 and not m.starts and not m.timers; passed()

# Lyrics from tags (lyrics.c ringnav_lyric): stock's loader (mocked) runs first; only when it left no
# lines for a local song does TagLib open the file, LYRICS then UNSYNCEDLYRICS, a line each into stock's
# list at a time no track reaches. Online queues, other rows and an unbound GOT entry ask nothing.
import subprocess
got=next(int(l.split()[0],16) for l in subprocess.run(['readelf','-AW',B/'stock-demo'],capture_output=True,text=True).stdout.splitlines() if l.endswith(' taglib_file_new'))
lib=symbols(B/'libtag_c.so.2.0.1')
assert got==O['TAGLIB_NEW_GOT'] and [lib[n] for n in ('taglib_file_new','taglib_property_get','taglib_property_free')]==[O['TAGLIB_FILE_NEW'],O['TAGLIB_PROPERTY_GET'],O['TAGLIB_PROPERTY_FREE']]
m=Machine(); assert m.get(GP-0x7f44)==0xa50000 and m.get(0x5c0e54)==0x8c445bc4 and m.get(0x5c0e40)==0x26245bd0; passed()  # lw $a0, MCL_LYRICS and addiu $a0, MCL_LYRIC_LOCK off the 0xa50000 page
m=LyricMachine({'LYRICS':'x'},lrc=['[00:01.00]a']); assert m.load()==1 and m.tag_calls==['stock'] and m.lines==['[00:01.00]a']; passed()
m=LyricMachine({'LYRICS':'First\r\n\nThird\n'}); assert m.load()==1 and m.asked==['LYRICS']
assert m.lines==[(FAR,'First'),(FAR,'Third')] and m.tag_calls==['stock',('new','/p/A'),'pfree','free'],m.tag_calls; passed()
m=LyricMachine({'UNSYNCEDLYRICS':'Only\rline'}); assert m.load()==1 and m.asked==['LYRICS','UNSYNCEDLYRICS'] and m.lines==[(FAR,'Only'),(FAR,'line')]; passed()
for empty in ('',None):
    m=LyricMachine({'LYRICS':empty,'UNSYNCEDLYRICS':'Fallback'}); assert m.load()==1 and m.asked==['LYRICS','UNSYNCEDLYRICS'] and m.lines==[(FAR,'Fallback')]
    assert m.tag_calls==['stock',('new','/p/A'),'pfree','pfree','free']; passed()  # each property list freed once
m=LyricMachine({}); assert m.load()==-1 and m.asked==['LYRICS','UNSYNCEDLYRICS'] and not m.lines and m.tag_calls==['stock',('new','/p/A'),'free']; passed()
for kw in ({'cls':0xf1},{'cls':0xf2},{'kind':4}):
    m=LyricMachine({'LYRICS':'x'},**kw); assert m.load()==-1 and m.tag_calls==['stock'] and not m.lines,kw; passed()
m=LyricMachine({'LYRICS':'x'},bound=False); assert m.load()==-1 and not m.asked and not m.lines and m.tag_calls[-1]=='free'; passed()
m=LyricMachine({'LYRICS':('a'*99+'\n')*700}); assert m.load()==1 and len(m.lines)==655 and m.lines[-1]==(FAR,'a'*99); passed()  # 64 KB
# A tag in LRC form (q2-deezer's synced lyrics): each stamped line at its stamp's whole seconds, as stock's
# .lrc parser keeps them, in time order, a line with two stamps twice; "[ar:...]" and the lines before the
# first stamp, and the unstamped ones after it, left out, and so is a stamp alone.
m=LyricMachine({'LYRICS':'[ar:Someone]\nIntro\n[00:12.50]Two\r\n[00:03]One\n[01:02.00][00:20.10]Both\nloose\n[00:30.00]\n'})
assert m.load()==1 and m.lines==[(3,'One'),(12,'Two'),(20,'Both'),(62,'Both')],m.lines; passed()
# Bracketed text that is no stamp leaves the lyrics plain.
m=LyricMachine({'LYRICS':'[Chorus]\nLa la\n[1:2]\n[00:61]x'}); assert m.load()==1
assert m.lines==[(FAR,'[Chorus]'),(FAR,'La la'),(FAR,'[1:2]'),(FAR,'[00:61]x')],m.lines; passed()

# Millisecond stamps and A2 word stamps ("<mm:ss.xx>" before a word): stock's list keeps whole seconds and
# the text without the word stamps, in millisecond order.
m=LyricMachine({'LYRICS':'[00:12.50]<00:12.50>Hel<00:12.90>lo <00:13.40>world<00:14.00>\n[00:15.05][00:40.00]<00:15.10>Twice\n[00:16]<00:16.00>\n'})
assert m.load()==1 and m.lines==[(12,'Hello world'),(15,'Twice'),(40,'Twice')],m.lines; passed()
m=LyricMachine({'LYRICS':'[00:01.999]a\n[00:01.5]b\n[00:01:25]c\n[00:01.012345]d\n'})
assert m.load()==1 and m.lines==[(1,'d'),(1,'c'),(1,'b'),(1,'a')],m.lines; passed()
m=LyricMachine({'LYRICS':'a<b>c <1:2> <00:61.00>x <00:01.00\n'}); assert m.load()==1 and m.lines==[(FAR,'a<b>c <1:2> <00:61.00>x <00:01.00')]; passed()
# Even spacing: no line keeps the spaces at its ends (ASCII's, no-break, ideographic, zero-width, a byte-order
# mark), and a blank one goes, an empty line between verses, a line of spaces, a stamp alone or CR CR LF's;
# lyrics that are all blank leave stock's result.
m=LyricMachine({'LYRICS':'One\r\r\nTwo\r\r\n\r\r\n\n\nThree\r\r\n'}); assert m.load()==1 and m.lines==[(FAR,'One'),(FAR,'Two'),(FAR,'Three')],m.lines; passed()
m=LyricMachine({'LYRICS':'  \t\n\u3000\n\u00a0x\u00a0 \n\u200b\n\ufeff  y  \v\n'}); assert m.load()==1 and m.lines==[(FAR,'x'),(FAR,'y')],m.lines; passed()
m=LyricMachine({'LYRICS':'[00:01.00]A\n[00:02.00]\n[00:03.00]  \u3000\n\n[00:04.00]  B  \n'}); assert m.load()==1 and m.lines==[(1,'A'),(4,'B')],m.lines; passed()
m=LyricMachine({'LYRICS':'[00:01.00] <00:01.00>Hi <00:01.50>there <00:02.00>\n'}); assert m.load()==1 and m.lines==[(1,'Hi there')]; passed()
m=LyricMachine({'LYRICS':' \n\r\n[00:02.00]\n'}); assert m.load()==-1 and not m.lines and m.tag_calls==['stock',('new','/p/A'),'pfree','free']; passed()

# A .lrc (stock's loader mocked: its fopen comes here, LYRIC_OPEN, then its parse) is read again, as a tag:
# its synced lines replace stock's whole seconds, word stamps cut out, blank lines gone, a UTF-8 mark at its
# start skipped; unsynced, stock's stay.
from build import LYRIC_OPEN
assert struct.unpack_from('<I',demo,fileoff(demo,LYRIC_OPEN[0]))[0]==jal(payload_syms['ringnav_lrc_open'])
lrc='\ufeff[ar:x]\n[00:01.20]<00:01.20>A<00:01.70>b\n[00:01.90]\n\n[00:00.50]  Zero\r\r\n'.encode()
m=LrcMachine(path='/mnt/mmc/a.lrc',files={'/mnt/mmc/a.lrc':lrc},lrc=[(1,'<00:01.20>A<00:01.70>b'),(1,' '),(0,'  Zero')])
assert m.load()==1 and m.lines==[(0,'Zero'),(1,'Ab')],m.lines; passed()
m=LrcMachine(path='/mnt/mmc/a.lrc',files={'/mnt/mmc/a.lrc':b'plain\nwords'},lrc=[(FAR,'plain'),(FAR,'words')])
assert m.load()==1 and m.lines==[(FAR,'plain'),(FAR,'words')]; passed()
# Stock's test of whether a .lrc is UTF-8 before it converts it from GB18030 (mclIsUtf8WithoutBOM) is
# ringnav_lrc_utf8's, over the file: stock's read 6 bytes from the first non-ASCII one and no 4-byte
# character, so an emoji, or a character starting 4 or 5 bytes on (Korean's one-syllable words), failed it.
m=LrcMachine(files={'/e':'[00:01.00]Hi 🎵\n'.encode(),'/q':'[00:01.00]Café da’s\n'.encode(),
                    '/k':'[00:01.00]나 는\n'.encode(),'/a':b'[00:01.00]plain\n',
                    '/g':'[00:01.00]你好\n'.encode('gb18030'),'/l':'[00:01.00]Café\n'.encode('latin-1')})
def is_utf8(path): return m.call(address=HOOKS['mclIsUtf8WithoutBOM'][0],args=(m.string(path),0,0,0),gap=0)
assert [is_utf8(p) for p in ('/e','/q','/k','/a','/g','/l','/none')]==[1,1,1,1,0,0,0]; passed()
# A card app's streamed track (a 0xf1 queue, id app:<gen>:<n>; tidal.c app_urls_play) reads the .lrc the app left
# beside its queue (app_lyrics: /tmp/q2-<id>.lyrics/<n>.lrc), synced or plain, for the latest queue only. au:
# lock[16], urls, n, gen at 72, play, lyr at 80.
m=app_lrc('app:3:2'); assert m.load()==1 and m.lines==[(1,'Hi'),(2,'there')] and m.k_opened=='/tmp/q2-jellyfin.lyrics/2.lrc',m.lines; passed()
m=app_lrc('app:3:2'); m.zero_freed=1; assert m.load()==1; t=m.get(payload_syms['ly.1']); assert t and [m.get(m.get(t+16)+i*4) for i in range(2)]==[72,105]; passed()  # the published table's words, read before the text is freed
m=app_lrc('app:3:2',body=b'\xef\xbb\xbfPlain\nwords\n'); assert m.load()==1 and m.lines==[(FAR,'Plain'),(FAR,'words')],m.lines; passed()
m=app_lrc('app:2:2'); assert m.load()==-1 and not m.lines; passed()  # an older queue's track
m=app_lrc('app:3:1'); assert m.load()==-1 and not m.lines; passed()  # the app left none for it
m=app_lrc('12345'); assert m.load()==-1 and not m.lines; passed()  # a Tidal track: none

# The lyrics page (lyrics.c, iPod). Each load sends its lines, milliseconds
# and word stamps, to the page; stock's rows (its builder mocked: a label a line, its text and lrc_time
# seconds, offset 0; its page init builds them too) become blank rows as high as their lines, LYRIC_SLOT for
# one row, which the list layout (mocked) stacks after a blank LYRIC_SLOT, each painted with its line; the
# page centres its playing line by its own clock, the player's whole seconds and time_now_ms. The canvas
# measures a character as half its font's pixels here.
SLOT=O['LYRIC_SLOT']; DIM,REST,LIT=(color_t(O[k]) for k in ('LYRIC_DIM','LYRIC_REST','LYRIC_LIT'))
class KaraokeMachine(LrcMachine):
    def __init__(self,tags={}):
        super().__init__(tags)
        self.k_inks=[]  # self.lrc: the page's scroll_lrc
        self.handlers[playing+12]='stock_playing'; self.handlers[0x53f19c]='k:rows'
        for n in ('widget_layout_children','widget_get_canvas','canvas_draw_text','canvas_measure_text'):
            self.handlers[syms[n]]='k:'+n
        self.handlers.pop(syms['mclGetPlayStatus']); self.word(PLAY_STATUS,2)
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        a,b,c,d=[u.reg_read(r) for r in REGS[:4]]; ret=0
        if name not in ('k:rows','k:widget_layout_children','k:widget_get_canvas','k:canvas_draw_text','k:canvas_measure_text'):
            return super().hook(u,address,size,unused)
        name=name[2:]
        if name=='rows': self.build()
        elif name=='widget_layout_children':  # list_view(x=X,y=Y,s=0): stacked from Y
            at=int(re.search(r'y=(\d+)',self.nodes[a]['children_layout'])[1])
            for k in self.nodes[a]['children']: self.word(k+O['W_Y'],at); at+=self.get(k+O['W_H'])
        elif name=='widget_get_canvas': ret=self.canvas
        elif name=='canvas_measure_text': u.reg_write(UC_MIPS_REG_F0,struct.unpack('<I',struct.pack('<f',c*self.font[1]/2))[0])
        elif name=='canvas_draw_text':
            self.k_inks.append((''.join(chr(self.get(b+4*j)) for j in range(c)),signed(d),signed(self.get(u.reg_read(UC_MIPS_REG_SP)+16)),
                              self.get(self.lcd+O['LCD_TEXT_COLOR']),self.font[1],self.clip,self.font[0]))
        self.returns(ret,clobber=True)
    def build(self):  # stock's rows: a 225 px label a line, 20 px high
        kids=[self.node('label',text=t,lrc_time=sec) for sec,t in self.lines]
        for k in kids: self.word(k+O['W_PARENT'],self.lrc); self.word(k+O['W_W'],225); self.word(k+O['W_H'],20)
        self.nodes[self.lrc]['children']=kids; self.word(self.lrc+O['SCROLL_Y'],0)
    def show(self,playtime=0,lrc=None,bar=False):  # Now Playing opened: stock's init builds the rows, then ringnav_playing
        self.playtime=playtime; self.lrc=lrc or self.node('scroll_view','scroll_lrc')  # lrc: AWTK reusing its memory
        self.word(self.lrc+O['W_W'],375); self.word(self.lrc+O['W_H'],178); self.build()
        self.slide=self.node('slide_view','slide_view',[self.lrc],value=1)
        self.slider=bar and self.node('slider','slider_play',max=225,value=playtime)  # bar: the progress bar
        kids=[self.slide]+[self.slider]*bool(bar)
        self.win=self.top=self.node('window','playing_page',kids); self.word(self.win+O['W_PARENT'],self.wm)
        assert self.call(address=playing,args=(self.win,7,0,0),gap=0)==0
        self.handlers[sleep_hook+12]='stock_sleep'; self.word(payload_syms['wheel_held'],1)
        return y(self)
    def rows(self): self.call(address=payload_syms['ringnav_lyric_rows'],args=(self.win,0,0,0),gap=0,clear=False); return y(self)
    def lyric_row(self,i): return self.nodes[self.lrc]['children'][i]
    def at_ms(self,ms=0): self.advance(ms,clear=False); return self.call(address=payload_syms['lyrics_now'],args=(0,0,0,0),gap=0,clear=False)
    def ink(self,i):  # each row's draws but the bold's (LYRIC_BOLD) a pixel right
        self.k_inks=[]; self.clip=(0,0,375,SLOT); self.paint(self.lyric_row(i),gap=0); return [x for x in self.k_inks if x[1]==16]
    def dirty(self): return [c[1] for c in self.calls if c[0]=='widget_invalidate_force' and c[1] in self.nodes[self.lrc]['children']]
def karaoke(lines=((5,'One'),(9,'Two two'),(12,'Three'),(20,'Four'),(30,'Five')),**kw):
    m=KaraokeMachine(**kw); m.lines=list(lines); return m
# The rows stock's init built turn blank rows the page's width, LYRIC_SLOT for a line of one row, line i's
# top (i + 1) slots down; with no load's table, the labels' (whole seconds, no word stamps). Before the
# first line the first sits in the middle, unlit, all LYRIC_REST; the playing line glides there on the page.
m=karaoke(); assert m.show(4)==0 and m.nodes[m.lrc]['children_layout']==f'list_view(x=0,y={SLOT},s=0)'
assert [(m.nodes[r]['text'],m.get(r+O['W_H']),m.get(r+O['W_W']),m.get(r+O['W_Y'])) for r in m.nodes[m.lrc]['children']]==[('',SLOT,375,(i+1)*SLOT) for i in range(5)]
assert [(x[0],x[3],x[6]) for x in m.ink(0)]==[('One',REST,'default')]; passed()  # the system font
assert settle(m)[-1]==0 and m.get(m.lrc+O['VIEW_CONTENT_H'])==4*SLOT+178; passed()  # the last line can reach the middle
m.playtime=5; assert settle(m)[-1]==0; m.playtime=9; ys=settle(m); assert ys[-1]==SLOT and 0<ys[0]<SLOT,ys; passed()
# Off the page it jumps, at stock's timer's pace (LYRIC_FOLLOW_MS); the wheel moves them a line a tick's
# worth (past a lone tick's nudge) and holds them, off the follow, until the page swipes away and back.
m.nodes[m.slide]['value']=0; m.playtime=12; assert loop(m)==SLOT and loop(m,ms=250)==2*SLOT
m.nodes[m.slide]['value']=1; loop(m)
loop(m,-28); loop(m,-28); m.word(payload_syms['wheel_held'],0); assert settle(m)[-1]==3*SLOT  # two ticks take over
m.word(payload_syms['wheel_held'],1); m.playtime=30; assert settle(m)[-1]==3*SLOT; passed()
m.nodes[m.slide]['value']=0; assert loop(m,ms=250)==3*SLOT; m.nodes[m.slide]['value']=1; assert settle(m)[-1]==3*SLOT; passed()
# Now Playing gone and opened again, they follow: the playing line.
f,ctx=m.handler(m.win,O['EVT_DESTROY']); m.call(address=f,args=(ctx,m.event,0,0),gap=0); m.show(30); assert settle(m)[-1]==4*SLOT; passed()
# Dark, the page in front follows at that pace too, by the whole second, reading no clock between.
m.byte(syms['g_backlight_status'],0); m.playtime=20; assert loop(m)==4*SLOT and loop(m,ms=250)==3*SLOT
m.byte(syms['g_backlight_status'],1); m.playtime=30; assert settle(m)[-1]==4*SLOT; passed()
# Another song starts at the top, and its first rows too; a refresh's rows for the same song keep the table
# and the place; a finger on the screen keeps them where they are.
m.word(O['MCL_POS'],2); m.playtime=0; assert loop(m)==0 and settle(m)[-1]==0 and m.rows()==0; passed()
m.playtime=12; assert settle(m)[-1]==2*SLOT and m.rows()==2*SLOT and settle(m)[-1]==2*SLOT; passed()
m.touch(); m.pressed=1; m.playtime=20; assert settle(m)[-1]==2*SLOT; m.pressed=0; assert settle(m)[-1]==3*SLOT; passed()  # a touch, then its press
# The clock: the first second seen puts it anywhere in that second (its middle, with a poll's slack);
# the next second narrows it to within a poll after that change; it never runs a poll past its second;
# paused it stays, and on Play goes on from there until the next second; a seek starts it again.
m=karaoke(); m.show(); POLL=250
m.playtime=8; assert m.at_ms()==8000+(999+POLL)//2 and m.at_ms(1000)==8999+POLL
m.playtime=9; assert m.at_ms()==9000+POLL//2 and m.at_ms(275)==9400
m.word(PLAY_STATUS,3); assert m.at_ms(500)==9400; m.word(PLAY_STATUS,2); assert m.at_ms()==9400 and m.at_ms(100)==9500
m.playtime=10; assert m.at_ms(10)==10000+POLL//2; m.playtime=60; assert m.at_ms(10)==60000+(999+POLL)//2; passed()
# The playing line, timed by the line alone (these lyrics have no word stamps), lit LYRIC_LIT whole as it
# starts, in the system font drawn three times a pixel apart: "Two two" one 34 px row (pitch 38) from x 16,
# centred in its slot. The other lines are LYRIC_REST; the clip comes back.
m=karaoke(); m.show(8); m.at_ms(); m.at_ms(1000); m.playtime=9; m.at_ms(); m.at_ms(275); loop(m,ms=0)  # 9400
assert m.ink(1)==[('Two two',16,12,LIT,34,(0,0,375,SLOT),'default')] and [x[1] for x in m.k_inks]==[16,17,18],m.k_inks
assert {x[3] for x in m.ink(0)+m.ink(2)}=={REST} and m.clip==(0,0,375,SLOT); passed()
m.advance(600,clear=False); loop(m,ms=0); assert [(x[3],x[5]) for x in m.ink(1)]==[(LIT,(0,0,375,SLOT))]; passed()
# Its rows repaint as the lit width moves, and the last line's as the next one starts.
m.calls=[]; loop(m); assert not m.dirty(); m.playtime=12; m.calls=[]; loop(m); assert m.dirty()[:2]==[m.lyric_row(1),m.lyric_row(2)]; passed()
# A line too wide for a row wraps at its last space, at the same 34 px (20 characters a row here, pitch 38),
# its row on the page as high as its rows plus the gap between lines (LYRIC_SLOT less a pitch), its text
# centred in it, two pixels less room for the bold; CJK breaks anywhere;
# past LYRIC_ROWS (4) rows the rest is cut.
m=karaoke([(10,'abcdefghi '*3+'abcdefghi'),(20,'字'*40),(30,'x'*60),(40,'One'),(50,'y'*150)]); m.show()
gap=SLOT-38; hs=[2*38+gap,2*38+gap,3*38+gap,SLOT,4*38+gap]
assert [m.get(m.lyric_row(i)+O['W_H']) for i in range(5)]==hs
assert [m.get(m.lyric_row(i)+O['W_Y']) for i in range(5)]==[SLOT+sum(hs[:i]) for i in range(5)]
def whole(i):  # its row at the top; each row's first draw
    m.word(m.lrc+O['SCROLL_Y'],m.get(m.lyric_row(i)+O['W_Y'])); return [x for x in m.ink(i) if x[1]==16]
assert [(x[0],x[2],x[4],x[6]) for x in whole(0)]==[('abcdefghi abcdefghi',12,34,'default'),('abcdefghi abcdefghi',50,34,'default')]
assert [(x[0],x[4],x[6]) for x in whole(1)]==[('字'*20,34,'default'),('字'*20,34,'default')] and [x[1] for x in m.k_inks]==[16,17,18]*2
assert [(len(x[0]),x[2]) for x in whole(2)]==[(20,12),(20,50),(20,88)] and [x[2] for x in whole(3)]==[12]
assert [len(x[0]) for x in whole(4)]==[20]*4; m.word(m.lrc+O['SCROLL_Y'],0); passed()
# The playing line is centred, however many rows it has: line 2's 135 px centre on the page's.
m.playtime=30; settle(m); off=SLOT+hs[0]+hs[1]-(178-hs[2])//2; assert y(m)==off; passed()  # C's division
# A row the page's edge cuts fades with the square of its share in view; out of view, or nearly, nothing.
def seen(i): top=SLOT+sum(hs[:i])-off; return max(0,min(top+hs[i],178)-max(top,0))
assert [seen(i) for i in range(5)]==[0,21,135,22,0]
assert [{x[3]>>24 for x in m.ink(i)} for i in range(5)]==[set(),{255*21*21//(97*97)},{255},{255*22*22//(SLOT*SLOT)},set()]; passed()
# Let go, the wheel leaves a row at the top, its lines all LYRIC_REST; Play/Pause held there moves nothing and opens
# the song menu, as anywhere on Now Playing.
SEEK='[00:05.00]One\n[00:09.70]'+'abcdefghi '*3+'abcdefghi\n[00:12.00]Three\n[00:20.00]Four\n'
def seek_page(status=2,tag=SEEK):
    m=karaoke([],tags={'LYRICS':tag}); m.load(); m.show(5,bar=True); m.word(PLAY_STATUS,status); settle(m); return m
def tone(m,i): return {x[3]&0xffffff for x in m.ink(i)}
m=seek_page(); assert y(m)==0 and tone(m,1)=={REST&0xffffff}
m.calls=[]; loop(m,-28); loop(m,-28); m.word(payload_syms['wheel_held'],0); ys=settle(m)
assert ys[-1] in [0]+[m.get(m.lyric_row(i)+O['W_Y']) for i in range(4)] and tone(m,1)=={REST&0xffffff},ys
assert long_play(m)==(True,0,[]) and song_menu(m); passed()
# Unsynced lyrics, or the art page, keep the song menu.
m=seek_page(tag='plain\nwords\n'); assert long_play(m)==(True,0,[]) and song_menu(m); passed()
m=seek_page(); m.nodes[m.slide]['value']=0; loop(m); assert long_play(m)==(True,0,[]) and song_menu(m); passed()
# With no memory for its table the page keeps stock's rows, their text and layout, and paints nothing over them.
m=karaoke(); m.mock('calloc@GLIBC_2.0'); m.fail_calloc=True; m.show(9)
assert [m.nodes[r]['text'] for r in m.nodes[m.lrc]['children']]==['One','Two two','Three','Four','Five']
assert 'children_layout' not in m.nodes[m.lrc]
assert m.ink(1)==[] and loop(m)==0 and m.ink(1)==[]; passed()
# Now Playing opened again in the last page's scroll view (AWTK's memory reused): its rows become the
# page's the same way, no stock text left.
m=karaoke(); m.show(9); f,ctx=m.handler(m.win,O['EVT_DESTROY']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
m.show(9,lrc=m.lrc)
assert {m.nodes[r]['text'] for r in m.nodes[m.lrc]['children']}=={''} and [x[3] for x in m.ink(1)]; passed()
# A load's table: its milliseconds and word stamps light each word as it is sung, stamp to stamp ("Hello
# world" 187 px, "Hel" 51, "Hello " 102), the last word at the sung pace (LYRIC_UNIT_MS a letter,
# LYRIC_MIN_MS at least); a line without word stamps lights whole; the page takes the table for the rows
# built from those lines, before them or after, and never for others: those get the labels' table.
tag='[00:12.50]<00:12.50>Hel<00:12.90>lo <00:13.40>world\n[00:15.00]Next\n'
def lit(m): return m.ink(0)[-1][5][2]-16
def at13125(m): m.at_ms(); m.at_ms(275); m.playtime=13; m.at_ms(); loop(m,ms=0)
m=karaoke([],tags={'LYRICS':tag}); m.load(); m.show(12); at13125(m); assert lit(m)==51+51*225//500
m.advance(675,clear=False); loop(m,ms=0); assert lit(m)==102+85*400//800; passed()  # 800 ms: "world" is 450
# Packs produce one glyph per syllable. Word stamps follow the compacted text, including after a resize.
for first, second, expected in [('கோ','டி','\ue95a\ue9f2'), ('कि','ना','\U000f0000\U000f0001')]:
    indic_tag=f'[00:12.50]<00:12.50>{first}<00:12.90>{second} <00:13.40>world\n[00:15.00]Next\n'
    tm=karaoke([],tags={'LYRICS':indic_tag})
    tamil_ready=payload_syms['tamil_font_ready']
    tm.u.hook_add(UC_HOOK_CODE,lambda *_: tm.returns(1),begin=tamil_ready,end=tamil_ready)
    table=struct.pack('>7H',1,2,0,2,4,0,1)+bytes.fromhex('153f283e')  # कि, ना
    addr=tm.alloc(len(table)); tm.u.mem_write(addr,table)
    tm.call(address=payload_syms['devanagari_map'],args=(addr,len(table),0,0),gap=0)
    tm.load(); tm.show(12); at13125(tm)
    assert {x[0] for x in tm.ink(0)}=={expected+' world'}
    assert lit(tm)==17+34*225//500
    tm.word(tm.lrc+O['W_W'],225)
    assert tm.call(address=payload_syms['lyrics_fit'],args=(tm.lrc,0,0,0),gap=0)
    assert {x[0] for x in tm.ink(0)}=={expected+' world'}
    assert lit(tm)==17+34*225//500; passed()
# Its row repaints as the lit width moves, at most every LYRIC_PAINT_MS (66 ms): 33 passes 8 ms apart, at
# the first pass past each, 3 times (it moved on most).
m.calls=[]; [loop(m) for _ in range(33)]; assert m.dirty().count(m.lyric_row(0))==3,m.dirty(); passed()
m.playtime=15; loop(m,ms=0); assert [(x[0],x[3],x[5]) for x in m.ink(1)]==[('Next',LIT,(0,0,375,SLOT))]; passed()
m=karaoke([(12,'Hello world'),(15,'Next')],tags={'LYRICS':tag}); m.show(12); m.load(); at13125(m); assert lit(m)==51+51*225//500; passed()
m=karaoke([],tags={'LYRICS':tag}); m.load(); m.lines=[(12,'Hello world'),(15,'Nest')]; m.show(12); at13125(m)
assert [x[3] for x in m.ink(0)]==[LIT]; passed()  # from 12 s, 900 ms: all sung
# Spaces trimmed from a line's ends take its word stamps with them: "Hi " is 51 px, "Hi there" 136, its last
# stamp at its end.
m=karaoke([],tags={'LYRICS':'[00:13.00] <00:13.00>Hi <00:13.50>there <00:14.00>\n[00:15.00]Next\n'}); m.load(); m.show(12)
at13125(m); assert lit(m)==51*125//500; m.advance(625,clear=False); loop(m,ms=0); assert lit(m)==51+85*250//500; passed()
# Centred Now Playing (IPOD NPCENTRED): a tap on its lyrics page, a touch that lifts within TAP_PX (10) of where
# it came down, puts the lyrics full screen: stock's column (slide_view_view, 80 in, 225 wide) goes over the
# page's other widgets, black and the window's width, its slide_view down to the page dots, and the lines wrap
# at the new width (lyrics_fit: 20 characters a row here, 11 in the column), back on the playing line, centred
# in the taller view. A tap off a synced line, Return, the slide_view taking a swipe (its abort), another page or another window
# once it is open bring the column back, in its place before the progress bar; not the full-screen art
# Enlarged Album Art opened, closing this pass. A swipe or a drag is no tap, no lyrics nothing to show.
class CentredMachine(KaraokeMachine):
    def __init__(self,centred='1'):
        CONFIG['NPCENTRED']=centred; super().__init__(); del CONFIG['NPCENTRED']; self.restack=True
        for n in ('widget_layout','widget_index_of'): self.handlers[syms[n]]='c:'+n
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        if not name.startswith('c:'): return super().hook(u,address,size,unused)
        a=u.reg_read(REGS[0]); ret=0
        if name=='c:widget_layout':  # the column's: the lyrics take its slide's size, 20 px short (tools/ipod.py),
            assert a==self.col       # and the scroll view's relayout clamps their offset (to the top here)
            self.word(self.lrc+O['W_W'],self.get(self.slide+O['W_W'])); self.word(self.lrc+O['W_H'],self.get(self.slide+O['W_H'])-20)
            self.word(self.lrc+O['SCROLL_Y'],0)
        else: ret=self.nodes[self.win]['children'].index(a)
        self.returns(ret,clobber=True)
    def show(self,playtime=0,lrc=None,slide='slide_view'):  # slide: the slide_view's name (another: a page without one); stock's page: the title, the column (its slide_view and dots), the bar
        self.playtime=playtime; self.lrc=self.node('scroll_view','scroll_lrc'); self.build()
        self.lyric=self.node('view','view_lyric',[self.node('list_view','view_lrc',[self.lrc])]); self.word(self.lrc+O['W_PARENT'],self.nodes[self.lyric]['children'][0])
        self.slide=self.node('slide_view',slide,[self.lyric],value=1)
        self.dots=self.node('slide_indicator','slide_indicator1'); self.word(self.dots+O['W_Y'],270)
        self.col=self.node('view','slide_view_view',[self.slide,self.dots]); self.word(self.slide+O['W_PARENT'],self.col)
        self.bar=self.node('slider','slider_play')
        self.win=self.top=self.node('window','playing_page',[self.node('hscroll_label','scrlabel_title'),self.col,self.bar])
        for w,box in ((self.win,(0,30,375,290)),(self.col,(80,0,225,290)),(self.slide,(0,0,225,198)),(self.lrc,(0,0,225,178))):
            for k,v in zip(('W_X','W_Y','W_W','W_H'),box): self.word(w+O[k],v)
        self.word(self.win+O['W_PARENT'],self.wm); self.stack=[self.win]
        assert self.call(address=playing,args=(self.win,7,0,0),gap=0)==0
        self.handlers[sleep_hook+12]='stock_sleep'; self.word(payload_syms['wheel_held'],1)
    def touch(self,kind,x=150,y=100):  # a pointer event on the lyrics page: its handler's answer
        f,ctx=self.handler(self.lyric,O[kind]); ev=self.alloc(0x20)
        for k,v in (('EVENT_TYPE',O[kind]),('EVENT_X',x),('EVENT_Y',y)): self.word(ev+O[k],v)
        r=self.call(address=f,args=(ctx,ev,0,0),gap=0,clear=False)
        assert r==0,(kind,r)  # never STOP: the slide_view's grab, and its swipe from the first move
        return r
    def tap(self,x=150,y=100,dx=0,dy=0):  # a finger down and up, a UI loop pass with each: no drag of the lines
        self.touch('EVT_POINTER_DOWN',x,y); self.pressed=1; loop(self)
        self.touch('EVT_POINTER_UP_BEFORE',x+dx,y+dy); self.pressed=0; loop(self)
    def full(self):  # the column's place, x and width, its slide_view's size and background, the rows' width
        return (self.nodes[self.win]['children'].index(self.col),self.get(self.col+O['W_X']),self.get(self.col+O['W_W']),
                self.get(self.slide+O['W_W']),self.get(self.slide+O['W_H']),self.nodes[self.col].get('style:normal:bg_color'),
                {self.get(r+O['W_W']) for r in self.nodes[self.lrc]['children']})
COLUMN,FULL=(1,80,225,225,198,'#00000000',{225}),(3,0,375,375,270,'#000000',{375})  # last: past the visualizer's Halo art too
def centred(lines=((5,'x'*15),(9,'Two two'),(12,'Three')),playtime=9,**kw):
    m=CentredMachine(**kw); m.lines=list(lines); m.show(playtime); return m
m=centred(); assert m.full()[1:3]==(80,225) and m.get(m.lyric_row(0)+O['W_H'])==2*38+SLOT-38  # two rows in the column
assert settle(m)[-1]==centre_of(m,1,178); loop(m,-56); m.word(payload_syms['wheel_held'],0); held=settle(m)[-1]  # the wheel holds them
m.tap(dx=8,dy=-8); assert m.full()==FULL,m.full()
assert m.get(m.lyric_row(0)+O['W_H'])==SLOT and settle(m)[-1]==centre_of(m,1,250)!=held; passed()  # one row; the playing line
m.tap(y=20); assert m.full()==COLUMN and settle(m)[-1]==centre_of(m,1,178); passed()  # above the lines: back
for end in ('return','abort','page'):
    m=centred(); m.tap(); assert m.full()==FULL,end
    if end=='return': assert m.call(O['KEY_RETURN'],gap=50)==11  # Return stays on the page
    elif end=='abort': m.touch('EVT_POINTER_DOWN'); m.pressed=1; m.touch('EVT_POINTER_ABORT',175,100); m.pressed=0  # the slide_view's, past the box
    else: m.nodes[m.slide]['value']=2; loop(m)
    assert m.full()==COLUMN,end; passed()
# Another window over the page leaves them full screen; a swipe the slide_view took (its abort)
# that comes back to where it began is no tap at the lift.
m=centred(); m.tap(); m.top=m.node('window','home_page'); loop(m); m.top=m.win; loop(m); assert m.full()==FULL
m.touch('EVT_POINTER_DOWN'); m.pressed=1; m.touch('EVT_POINTER_ABORT',220,100)
m.touch('EVT_POINTER_UP_BEFORE'); m.pressed=0; assert m.full()==COLUMN; passed()
for dx,dy in ((70,0),(0,40),(41,0),(0,11)):  # a swipe, a drag of the lines, past TAP_PX: the column untouched
    m=centred(); m.tap(dx=dx,dy=dy); assert m.full()[:6]==COLUMN[:5]+(None,),(dx,dy,m.full()); passed()
m=centred(lines=()); m.tap(); assert m.full()[:6]==COLUMN[:5]+(None,),m.full(); passed()  # no lyrics
# Both layouts' lyrics take np_lyric_touch.
for on in ('1','0'):
    m=centred(centred=on); want=[(O[k],payload_syms['np_lyric_touch'],0) for k in ('EVT_POINTER_DOWN','EVT_POINTER_UP_BEFORE','EVT_POINTER_ABORT')]
    assert m.nodes[m.lyric].get('handlers',[])==want,(on,m.nodes[m.lyric].get('handlers')); passed()
# The iPod page (Centred off): its column, under the 40 px top row and over the bar, takes the whole window, the
# dots NP_FULL_FOOT above its foot and view_lrc from the top to 20 px above them, both by their self_layout; a tap off the lines,
# or Return, puts it all back.
def ipod_full():
    m=centred(centred='0'); view=m.nodes[m.lyric]['children'][0]
    for w,box in ((m.col,(0,40,375,192)),(m.slide,(0,0,375,186)),(view,(0,0,375,178))):
        for k,v in zip(('W_X','W_Y','W_W','W_H'),box): m.word(w+O[k],v)
    m.word(m.dots+O['W_Y'],182); return m,view
for end in ('tap','return'):
    m,view=ipod_full(); m.tap()
    assert where(m,view)==((3,0,375,375,270,'#000000'),[0,290],('0','270','100%','10'),('0','0','100%','-20')),where(m,view)
    if end=='tap': m.tap(y=20)
    else: assert m.call(O['KEY_RETURN'],gap=50)==11
    assert where(m,view)==((1,0,375,375,186,'#00000000'),[40,192],('0','182','100%','10'),('0','0','100%','178')),where(m,view); passed()
# Centred Now Playing switched on meanwhile (from a window over the page) changes only the next Now Playing:
# they leave full screen as the iPod layout they came in.
NPC=m.get(payload_syms['setting_values']+4*re.findall(r'&st\.(\w+)',re.search(r'setting_values\[\] = \{([^}]*)\}',
          (ROOT/'patch/theme_engine.c').read_text()).group(1)).index('np_centred'))
m,view=ipod_full(); m.tap(); m.word(NPC,1); m.tap(y=20); m.word(NPC,0)
assert where(m,view)==((1,0,375,375,186,'#00000000'),[40,192],('0','182','100%','10'),('0','0','100%','178')),where(m,view); passed()
# A tap goes full screen however long the finger stayed down. There a tap on a synced line seeks and stays full
# screen. A swipe or a drag cancels the tap. Only a swipe ends full screen.
def tap_line(m,y=160,dy=0,abort=False,ms=0,dx=0):
    m.calls=[]; m.touch('EVT_POINTER_DOWN',150,y); m.pressed=1; loop(m)
    if abort: m.touch('EVT_POINTER_ABORT',150+dx,y+dy)  # where the finger is
    if ms: m.advance(ms,clear=False)
    m.touch('EVT_POINTER_UP_BEFORE',150+dx,y+dy); m.pressed=0; loop(m); return moves(m)
for on in ('1','0'):
    m=centred(centred=on); settle(m)
    for kw in ({'dx':11,'abort':True},{'dy':10,'abort':True},{'dy':40},{'dx':-25}):
        assert tap_line(m,**kw)==[] and not full_on(m),kw
    assert tap_line(m,ms=O['RATE_HOLD_MS'])==[] and full_on(m); settle(m); passed()  # a long press is a tap
    assert tap_line(m,125)==[('player_seek_time',9)] and full_on(m) and m.nodes[m.bar]['value']==9; passed()
    assert tap_line(m,dy=10,abort=True)==[] and full_on(m); passed()  # drag to another line
    assert tap_line(m,dx=11,abort=True)==[] and not full_on(m); passed()  # the slide_view's swipe ends it
# Both rows of a wrapped line seek to its start, including while scrolled. The second tap is paused.
m=centred(lines=((5,'One'),(9,'x'*30),(12,'Three'))); m.tap(); settle(m)
top=m.get(m.lyric_row(1)+O['W_Y'])-y(m)
assert m.get(m.lyric_row(1)+O['W_H'])==SLOT+38 and y(m)>0
assert tap_line(m,top+29)==[('player_seek_time',9)] and full_on(m)
m.word(PLAY_STATUS,3)
assert tap_line(m,top+29+38)==[('mclSetSeek',9)] and full_on(m); passed()
# Unsynced lines: full screen and back without a seek.
m=centred(lines=((FAR,'x'*15),(FAR,'Two two'),(FAR,'Three'))); settle(m); m.tap(); settle(m); assert full_on(m)
assert tap_line(m)==[] and not full_on(m); passed()
# A page without stock's slide_view (a layout of its own) has no column: a tap on its lyrics leaves
# everything as it was, where np_full read the column off a NULL slide_view (W_PARENT at 0x48).
m=CentredMachine(); m.lines=[(5,'x'*15),(9,'Two two'),(12,'Three')]; m.show(9,slide='pages')
m.tap(); assert m.full()[:6]==COLUMN[:5]+(None,),m.full()
m.tap(); assert m.full()[:6]==COLUMN[:5]+(None,),m.full(); passed()
# Download Album Lyrics (onlinematch.c ringnav_playermore): after stock's 8 ⋯ rows (its init mocked), one
# more in stock's row widgets and 20 px label, under Download Cover & Lyrics (PLAYMORE_ROWS' kind 4), its
# button unnamed so stock's row click (an atoi of the name) never sees it; only for a playing song on the
# card with an album. A press asks for Wi-Fi first, copies the album's tracks off stock's records (a CUE
# track left out) and starts the worker; the row shows its progress, a press while it runs cancels, the
# page's end leaves it running, and the timer joins it and toasts the summary. USB storage stops it quietly.
# The job's own steps are test/peq.py's album_check. Song Options heads local queues, after AirPlay when installed.
assert [m.get(O['PLAYMORE_ROWS']+4*i) for i in range(O['PLAYMORE_COUNT'])]==[2,3,4,5,6,7,0,1]  # Download Cover & Lyrics third
m=AlbumLyricsMachine(); kids=m.more(); row=kids[5]
assert len(kids)==11 and [k for k in kids[2:] if k!=row]==m.stock and m.nodes[row]['style']=='s_listitem_black'
assert [k for k in kids if m.nodes[k]['visible']]==[*kids[:2],m.stock[2],row,*m.stock[5:]]
air=m.nodes[m.nodes[kids[0]]['children'][0]]['children']
assert m.nodes[air[0]]['image']=='airplay' and m.nodes[air[1]]['text']=='AirPlay'
options=m.nodes[kids[1]]['children'][0]; icon,label,arrow=m.nodes[options]['children']
assert m.nodes[icon]['image']=='player_playlist' and m.nodes[label]['text']=='Song Options' and m.nodes[arrow]['image']=='list_into'
assert not m.nodes[options].get('name') and m.handler(options,O['EVT_CLICK'])[1]==m.top
button=m.nodes[row]['children'][0]; icon,label=m.nodes[button]['children']
assert m.nodes[button]['style']=='s_btn_listitem' and not m.nodes[button].get('name')
assert [m.get(button+O[k]) for k in ('W_X','W_Y','W_W','W_H')]==[20,0,335,70]
assert m.nodes[icon]['image']=='player_onlinesearch' and [m.get(icon+O[k]) for k in ('W_X','W_W','W_H')]==[10,52,70]
assert m.nodes[label]['style']=='s_scrlabel_white24l' and m.nodes[label]['text']=='Download Album Lyrics'
assert [m.get(label+O[k]) for k in ('W_X','W_W','W_H')]==[72,253,70]; passed()
m=AlbumLyricsMachine(cls=0xf1); assert len(m.more())==9 and all(m.nodes[k]['visible'] for k in m.stock); passed()  # online: no hold menu
m=AlbumLyricsMachine(); m.missing=True; kids=m.more()  # Song Options first, Download Album Lyrics below Download Cover & Lyrics
assert len(kids)==10 and kids[1:4]+kids[5:]==m.stock; passed()
for off,v in (('REC_TYPE',4),('REC_ALBUM',0),('REC_PATH',0)):  # a folder, no album tag, no path
    m=AlbumLyricsMachine(); m.word(m.playing()+O[off],v); assert len(m.more())==10,off; passed()
m=AlbumLyricsMachine(); m.word(m.playing()+O['REC_PATH'],m.string('http://x/y')); assert len(m.more())==10; passed()
m=AlbumLyricsMachine(); assert len(m.more(7))==7 and all(m.nodes[k]['visible'] for k in m.stock); passed()  # not stock's rows: left as they are
m,label,press=album_lyrics_page()
m.wifi=-1; press(); assert m.toasts[-1][3]=='Connect to Wi-Fi first' and not m.threads; m.wifi=3
press(); assert len(m.threads)==1 and m.nodes[label]['text']=='Downloading 1 of 2'
worker,arg=m.threads[-1]; press(); assert len(m.threads)==1  # a second press: cancelling, no second job
assert m.nodes[label]['text']=='Cancelling…'; passed()
m,label,press=album_lyrics_page(); press(); worker,arg=m.threads[-1]
m.advance(500,clear=False); assert ('reset_poweroptions_timer',1,1,0) in [c[:4] for c in m.calls] and m.nodes[label]['text']=='Downloading 1 of 2'
f,ctx=m.handler(label,O['EVT_DESTROY']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)  # the page closes: the job goes on
m.missing=False; assert m.call(address=worker,args=(arg,0,0,0),gap=0,count=5_000_000)==0
assert m.accessed==['/p/T1','/p/T1.lrc','/p/T2','/p/T2.lrc'],m.accessed  # each song's own .lrc found: none fetched
n=len(m.toasts); m.advance(500,clear=False)
assert len(m.toasts)==n+1 and m.toasts[-1][3]=='Album lyrics: 2 already had lyrics' and m.joins==[77]; passed()
press_count=len(m.threads); m.advance(1000); assert len(m.threads)==press_count and len(m.toasts)==n+1; passed()  # the timer has ended
m,label,press=album_lyrics_page(); press(); worker,arg=m.threads[-1]; press()  # cancelled before its first song
assert m.call(address=worker,args=(arg,0,0,0),gap=0,count=5_000_000)==0 and not m.accessed
m.advance(500,clear=False); assert m.toasts[-1][3]=='Cancelled' and m.nodes[label]['text']=='Download Album Lyrics'; passed()
m,label,press=album_lyrics_page(); press(); worker,arg=m.threads[-1]; n=len(m.toasts)
assert m.call(address=payload_syms['album_lyrics_stop'],args=(0,0,0,0),gap=0)==0 and m.joins==[77]  # USB storage: joined first
m.advance(500,clear=False); assert len(m.toasts)==n and m.nodes[label]['text']=='Download Album Lyrics'; passed()
m.found=[]; press(); assert m.toasts[-1][3]=='No album songs on the card' and len(m.threads)==1; passed()

# Sparse populated initials: one destination per sustained tick, both directions, utilities
# and wrap edges. Album and Artist share article handling; nonalphabetical sorts stay single-step.
m=CoverflowMachine(albums=8)
for r,name in zip(m.albums,['Apple One','The Apple','Dawn','Dusk','Zulu','9 Lives','-Noise','Été']):
    m.word(r+O['REC_ALBUM'],m.string(name))
m.open()
assert cf_jump(m,0,1)==(2,ord('D')) and cf_jump(m,3,-1)==(3,ord('A'))
assert cf_jump(m,2,-1)==(2,ord('A')) and cf_jump(m,4,1)==(1,ord('#'))
assert cf_jump(m,5,1)==(2,ord('É')) and cf_jump(m,7,1)==(1,0)
assert cf_jump(m,0,-1)==(1,0) and cf_jump(m,1,-1)==(2,0)
assert cf_jump(m,8,1)==(1,0) and cf_jump(m,9,1)==(1,0); passed()
# Unicode punctuation/numbers and missing names share #; letters retain their codepoints.
for name,want in (('١ Song',ord('#')),('० Song',ord('#')),('-Song',ord('#')),('',ord('#')),
                  ('Жизнь',ord('Ж')),('東京',ord('東')),('Ａ Song',ord('Ａ')),('Ｂ Song',ord('Ｂ')),
                  ('Ⰰ Song',ord('Ⰰ'))):
    m=CoverflowMachine(albums=2)
    m.word(m.albums[1]+O['REC_ALBUM'],m.string(name)); m.open()
    assert cf_jump(m,0,1)==(1,want); passed()
m=CoverflowMachine(albums=2); m.word(m.albums[1]+O['REC_ALBUM'],m.string('Unknown Album'))
m.word(m.albums[1]+O['REC_ID'],0xffffffff); m.open(); assert cf_jump(m,0,1)==(1,ord('#')); passed()
# Cover Flow's wheel step is its own kind: Classic's the follow, Minimal's as the carousel's.
m=CoverflowMachine(albums=3); m.open(); step_ticks(m,m.slide,(0,200,8),(50,120,8))
set_motion(m,'coverflow_step',250,2); set_motion(m,'coverflow_step_fast',170,4); set_motion(m,'step',90,1)
step_ticks(m,m.slide,(500,250,2),(50,170,4)); passed()


# A time's seconds (toolsTimeConvert): the payload's reads every one that fits stock's buffer as stock's does, and a longer
# one, from an .lrc, LRCLIB or a CUE sheet, comes back to its caller with the caller's registers.
class TimeMachine(Machine):
    def __init__(self,patched):
        super().__init__(patched)
        for n in ('strcpy@GLIBC_2.0','strchr@GLIBC_2.0'): self.handlers[syms[n]]='time:'+n[:6]
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,''); a,b=(u.reg_read(r) for r in REGS[:2])
        if name=='time:strcpy': u.mem_write(a,self.raw(b)+b'\0'); return self.returns(a)
        if name=='time:strchr': at=self.raw(a).find(bytes([b])); return self.returns(a+at if at>=0 else 0)
        return super().hook(u,address,size,unused)
    def seconds(self,text): return signed(self.call(address=syms['toolsTimeConvert'],args=(self.string(text),0,0,0),gap=0))
ours,stock=TimeMachine(True),TimeMachine(False)
for text in ('00:00','03:21.55','1:02:03','01:02:03.999','59','12.5','','.5',':',':07','7:','1:2:3:4','99:59.99','ar:Artist','00:01:02.12345678','1a2','0x10','-5','1.2:3','5:5a5.5','9999:59'):
    assert ours.seconds(text)==stock.seconds(text),text; passed()
for text,expected in (('2x and then a long note about how the chorus goes'*3,2),('1'*18,0),('0'*300+':01',1),('596523:14:07',0x7fffffff),('596523:14:08',0)):
    assert ours.seconds(text)==expected,text; passed()  # the machine's call checks the caller's registers
