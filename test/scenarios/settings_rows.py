"""Settings rows: Swap L/R, Folder Root, Crossfade, Resume Songs, wheel sensitivity, Hold Return and Night Shift."""
from q2emu import *
from unicorn import UC_HOOK_MEM_WRITE

# Balance is stock's first row. Swap L/R has its own persistent flag.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_CHANNELS,cls=MonoMachine)
assert texts()==['Mono Audio','Crossfeed: Off','Stereo Width','Swap L/R']
assert row_text(m,rows[2])=='Stereo Width: 100%'
assert click(-1)==[(1,'Q2POD','SWAPLR')] and texts()[-1]=='Swap L/R' and m.get(m.flag)==1
assert click(-1)==[(0,'Q2POD','SWAPLR')] and texts()[-1]=='Swap L/R' and m.get(m.flag)==0
passed()

class RoomMachine(MonoMachine):
    refuse=False
    def __init__(self):
        super().__init__()
        self.handlers.pop(syms['mclGetOutputWay'])  # run stock's getter, initially Bluetooth
        self.word(OUTPUT_WAY,1)
        self.updates=[]
        self.u.hook_add(UC_HOOK_MEM_WRITE,lambda u,a,p,n,v,data:data.append(v),self.updates,begin=self.flag,end=self.flag+3)
    def hook(self,u,address,size,unused):
        if self.refuse and address==syms['write_int_config']:
            self.returns(-1); return
        return super().hook(u,address,size,unused)

# Power and room are independent. Prepare contrast while off, then listen to the selected mix.
width=(18<<3)|(1<<8)  # 115%, Smart
effects=width|(1<<9)  # Low
studio=effects|4|(4<<11)
spatial=(9<<3)|(1<<8)|(1<<9)|4|(3<<11)  # 130%, Smart, Low
full=1<<14
presence=2<<14
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_DSE,cls=RoomMachine)
both_auto=(31<<3)|(1<<8)|(3<<9)
assert row_text(m,rows[0])=='DSE: Off' and row_text(m,rows[1])=='Presets: Spatial'
assert click(0)==[(3,'Q2POD','DSEXROOM'),(1,'Q2POD','SURROUND'),(21,'Q2POD','STEREOWIDTH'),(155,'Q2POD','DSEFDSP'),(2,'Q2POD','WIDTHMODE')]
assert [row_text(m,r) for r in rows[2:5]]==['Auto Width Bias: 0','Smart Width: Auto','Dynamics: Auto']
assert m.get(m.flag)==both_auto|4|(3<<11)|full
auto_width=(31<<3)|(1<<8)
studio_preset=auto_width|4|(4<<11)
spatial_preset=both_auto|4|(3<<11)|full
direct=both_auto|4|(5<<11)|full
for room,name,word,level in [(7,'Off',direct,None),(4,'Studio',studio_preset,0),(3,'Spatial',spatial_preset,1)]*2:
    m.updates.clear()
    writes=click(1)
    expected=[(room,'Q2POD','DSEXROOM')]
    if level is not None: expected.append((level,'Q2POD','DSECONTRAST'))
    assert writes[-len(expected):]==expected and row_text(m,rows[0])=='DSE: On'
    assert row_text(m,rows[1])=='Presets: '+name and m.updates==[word]
assert click(4)==[(71,'Q2POD','DSEFDSP')] and row_text(m,rows[4])=='Dynamics: gain_low'
assert click(4)==[(113,'Q2POD','DSEFDSP')] and click(4)==[(29,'Q2POD','DSEFDSP')]
assert click(1) and m.get(m.flag)==direct & ~(3<<9)
assert click(3)==[(0,'Q2POD','WIDTHMODE')] and row_text(m,rows[2])=='Stereo Width: 115%'
assert click(4)==[(143,'Q2POD','DSEDIRECT')] and row_text(m,rows[4])=='Dynamics: Auto'
assert click(5)==[(2,'Q2POD','DSECONTRAST')] and row_text(m,rows[5])=='Spectral Contrast: Presence only'
assert m.get(m.flag)==4|(5<<11)|(18<<3)|(3<<9)|presence
assert click(1) and m.get(m.flag)==studio_preset
assert click(1) and m.get(m.flag)==spatial_preset & ~(3<<9) and row_text(m,rows[4])=='Dynamics: Off'
passed()

# A previously configured player retains the original Studio and Low defaults.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',{'SURROUND':'0'},stock_rows=13,sub=PLAY_DSE,cls=RoomMachine)
assert texts()==['DSE','Presets','Stereo Width','Smart Width','Dynamics','Spectral Contrast']
assert [row_text(m,r) for r in rows]==['DSE: Off','Presets: Studio','Stereo Width: 100%','Smart Width: Off','Dynamics: Off','Spectral Contrast: Full range']
assert all(m.nodes[r]['visible'] for r in rows)

for level,name in [(2,'Presence only'),(0,'Off'),(1,'Full range')]:
    assert click(5)==[(level,'Q2POD','DSECONTRAST')] and row_text(m,rows[5])=='Spectral Contrast: '+name and not m.updates
assert click(0)==[(1,'Q2POD','SURROUND'),(21,'Q2POD','STEREOWIDTH'),(80,'Q2POD','DSESTDSP'),(1,'Q2POD','WIDTHMODE')]
assert row_text(m,rows[0])=='DSE: On'
assert m.get(m.flag)==studio|full
assert row_text(m,rows[2])=='Stereo Width: 115%' and row_text(m,rows[3])=='Smart Width: On' and row_text(m,rows[4])=='Dynamics: gain_low'
assert click(5)==[(2,'Q2POD','DSECONTRAST')] and row_text(m,rows[5])=='Spectral Contrast: Presence only'
assert m.get(m.flag)==studio|presence
assert click(5)==[(0,'Q2POD','DSECONTRAST')] and row_text(m,rows[5])=='Spectral Contrast: Off' and m.get(m.flag)==studio
assert click(1)==[(155,'Q2POD','DSEFDSP'),(3,'Q2POD','DSEXROOM'),(2,'Q2POD','WIDTHMODE'),(1,'Q2POD','DSECONTRAST')]
assert [row_text(m,r) for r in rows[1:]]==['Presets: Spatial','Auto Width Bias: 0','Smart Width: Auto','Dynamics: Auto','Spectral Contrast: Full range']
for name,word in [('Off',direct),('Studio',studio_preset),('Spatial',spatial_preset)]*2:
    m.updates.clear()
    assert click(1) and row_text(m,rows[0])=='DSE: On' and row_text(m,rows[1])=='Presets: '+name
    assert m.updates==[word]  # no intermediate bypass or ordinary width
assert click(0)==[(0,'Q2POD','SURROUND')] and row_text(m,rows[0])=='DSE: Off' and m.get(m.flag)==auto_width
assert click(0)==[(1,'Q2POD','SURROUND')] and m.get(m.flag)==spatial_preset
passed()

# The left tile resumes the selected room, then alternates rooms without switching off.
for config,initial,first in [({'SURROUND':'0'},'Off',studio|full),
                             ({'DSEXROOM':'7','DSEDIRECT':'5','DSECONTRAST':'0'},'Off',4|(5<<11)),
                             ({'SURROUND':'2','CROSSFEED':'2','DSEXROOM':'7','DSEDIRECT':'5'},'Paused',4|(5<<11)|full),
                             ({'SURROUND':'2','CROSSFEED':'2','DSEXROOM':'3','DSECONTRAST':'0'},'Paused',spatial)]:
    m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',config,stock_rows=13,sub=PLAY_DSE,cls=RoomMachine)
    m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
    m.call(address=payload_syms['sound_panel_open'],args=(m.top,0,0,0),gap=0)
    card=m.nodes[m.top]['children'][-1]
    left=min(m.nodes[card]['children'],key=lambda b:wbox(m,b)[0])
    def tile(key):
        m.updates.clear()
        assert m.call(address=payload_syms['sound_panel_key'],args=(m.top,O[key],0,0),gap=0)==1
        return [m.nodes[c]['text'] for c in m.nodes[left]['children']]
    assert tile('KEY_PREV')==['DSE',initial]
    pair=[spatial_preset,studio_preset] if first==studio|full else [studio_preset,spatial_preset]
    for word in [first]+pair*2:
        name={3:'Spatial',4:'Studio',5:'Off'}[word>>11&7]
        assert tile('KEY_CENTER')==['DSE','On' if name=='Off' else name] and m.updates==[word]
        assert row_text(m,rows[0])=='DSE: On' and row_text(m,rows[1])=='Presets: '+name
    m.refuse=True
    assert tile('KEY_CENTER')==['DSE',name] and not m.updates and m.get(m.flag)==word
passed()

# A saved mix survives reopening. Retired and unknown rooms fall back to Studio.
cfg={'SWAPLR':'1','CROSSFEED':'2','SURROUND':'1','STEREOWIDTH':'9','WIDTHMODE':'1','DYNAMICS':'2'}
cfg.update(DSE1DSP='114',DSEXDSP='114',DSESPDSP='114',DSEFDSP='114',DSESTDSP='114',DSEDIRECT='114')
for saved in ['0','1','2','3','4','5','6','7','8','-1']:
    name={'3':'Spatial','7':'Off'}.get(saved,'Studio')
    m,rows,texts,*_=settings_page('audioset','scroll_view_playset',dict(cfg,DSEXROOM=saved),stock_rows=13,sub=PLAY_DSE)
    assert row_text(m,rows[0])=='DSE: On' and row_text(m,rows[1])=='Presets: '+name
    assert row_text(m,rows[2])=='Stereo Width: 140%' and row_text(m,rows[3])=='Smart Width: On' and row_text(m,rows[4])=='Dynamics: gain_high'

# Migrate Spatial's 140% and Smart off once. DSE Off restores only ordinary Dynamics.
config={'SURROUND':'1','DSEXROOM':'3','DSEFDSP':'93','DSEDIRECT':'80'}
m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',config,stock_rows=13,sub=PLAY_DSE,cls=RoomMachine)
m.call(address=payload_syms['crossfeed_sync'],args=(0,0,0,0),gap=0)
custom=(10<<3)|(2<<9)|4|full
assert m.get(m.flag)==custom|(3<<11)
m.updates.clear(); m.refuse=True
assert not click(1) and not m.updates and row_text(m,rows[1])=='Presets: Spatial'
m.refuse=False
assert click(1)==[(93,'Q2POD','DSEDIRECT'),(7,'Q2POD','DSEXROOM'),(9,'Q2POD','STEREOWIDTH'),(0,'Q2POD','WIDTHMODE')]
assert m.updates==[custom|(5<<11)] and row_text(m,rows[1])=='Presets: Off'
m.updates.clear()
assert click(1)==[(30,'Q2POD','DSESTDSP'),(4,'Q2POD','DSEXROOM'),(2,'Q2POD','WIDTHMODE'),(0,'Q2POD','DSECONTRAST')]
assert m.updates==[studio_preset]
assert row_text(m,rows[3])=='Smart Width: Auto' and row_text(m,rows[4])=='Dynamics: Off'
assert click(0)==[(0,'Q2POD','SURROUND')] and m.get(m.flag)==auto_width
assert click(0)==[(1,'Q2POD','SURROUND')] and m.get(m.flag)==studio_preset
assert click(3)==[(0,'Q2POD','WIDTHMODE')] and row_text(m,rows[2])=='Stereo Width: 140%'
assert click(4)==[(135,'Q2POD','DSESTDSP')] and row_text(m,rows[4])=='Dynamics: Auto'
assert click(5)==[(1,'Q2POD','DSECONTRAST')] and m.get(m.flag)==(10<<3)|(3<<9)|4|(4<<11)|full
passed()

# Every route change keeps the stereo mix. Only headphones get a room and its contrast.
# Old cancellation keys must not affect the sound, even at their former maximum.
config=dict(cfg,DSECONTRAST='2',DSEPHASE='2',DSEDEPTH='20')
m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',config,stock_rows=13,sub=PLAY_DSE,cls=RoomMachine)
ordinary=auto_width|(2<<9)  # High
for i,(way,jack,po,bal,line,phones) in enumerate([
        (1,0,0,0,0,1),(0,0,1,0,0,1),(0,1,0,1,0,1),  # Bluetooth and both jacks
        (0,0,1,0,1,0),(2,0,1,0,0,0),(0,0,0,0,0,0),(0,0,1,0,0,1)]):
    m.word(OUTPUT_WAY,way)
    for key,value in [('g_headset_output',jack),('g_po_status',po),('g_bal_status',bal),('g_output_way',line)]:
        m.byte(syms[key],value)
    m.call(address=payload_syms['crossfeed_sync'],args=(0,0,0,0),gap=0)
    if i: assert m.get(m.flag)==(studio_preset if phones else auto_width)
    for room,key,mix,word,stereo in [(3,'DSEFDSP',156,spatial_preset,both_auto),(7,'DSEDIRECT',156,direct,both_auto),
                                     (4,'DSESTDSP',30,studio_preset,auto_width)]:
        reset=[] if i else [(mix,'Q2POD',key)]
        m.updates.clear()
        writes=click(1)
        assert writes[:len(reset)+1]==reset+[(room,'Q2POD','DSEXROOM')]
        assert m.updates==([word] if phones else [] if room==7 else [stereo])
assert not any(r[2] in ('DSEPHASE','DSEDEPTH') for r in m.config_reads)
m.updates.clear()
m.refuse=True
for index in (0,1,5):
    assert not click(index) and not m.updates and m.get(m.flag)==studio_preset
assert [row_text(m,rows[i]) for i in (0,1,5)]==['DSE: On','Presets: Studio','Spectral Contrast: Off']
m.refuse=False
# Opening Channels shares DSE's width. Crossfeed pauses DSE and restores ordinary Dynamics.
m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_CHANNELS,cls=lambda:m)
assert texts()[1]=='Crossfeed: Paused' and row_text(m,rows[2])=='Auto Width Bias: 0'
assert click(1)==[(2,'Q2POD','SURROUND')] and m.get(m.flag)==ordinary|2
m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_DSE,cls=lambda:m)
assert row_text(m,rows[0])=='DSE: Paused' and row_text(m,rows[2])=='Auto Width Bias: 0'
m.updates.clear()
assert click(1)==[(3,'Q2POD','DSEXROOM'),(1,'Q2POD','DSECONTRAST')] and row_text(m,rows[1])=='Presets: Spatial'
assert click(1)==[(7,'Q2POD','DSEXROOM')] and row_text(m,rows[1])=='Presets: Off'
assert click(1)==[(4,'Q2POD','DSEXROOM'),(0,'Q2POD','DSECONTRAST')] and row_text(m,rows[1])=='Presets: Studio'
assert click(5)==[(1,'Q2POD','DSECONTRAST')]
assert row_text(m,rows[0])=='DSE: Paused' and m.get(m.flag)==ordinary|2 and not m.updates
assert click(0)==[(1,'Q2POD','SURROUND')] and m.updates==[studio_preset|full]
assert click(0)==[(0,'Q2POD','SURROUND')] and m.get(m.flag)==ordinary|2 and row_text(m,rows[0])=='DSE: Off'
assert row_text(m,rows[2])=='Auto Width Bias: 0' and m.get(m.flag)==(31<<3)|(1<<8)|(2<<9)|2
assert click(3)==[(0,'Q2POD','WIDTHMODE')] and row_text(m,rows[3])=='Smart Width: Off'
assert row_text(m,rows[2])=='Stereo Width: 140%'
assert click(4)==[(0,'Q2POD','DYNAMICS')] and m.get(m.flag)==(10<<3)|2
for level,name in [(3,'Auto'),(1,'gain_low'),(2,'gain_high'),(0,'Off')]:
    assert click(4)==[(level,'Q2POD','DYNAMICS')] and row_text(m,rows[4])=='Dynamics: '+name
    assert m.get(m.flag)==(10<<3)|(level<<9)|2
passed()

# Folder Root (#49): the row cycles the card's top-level folders, case aside, then the card, saving Q2POD
# FOLDERROOT each time. Not offered: files, dot-folders, names with an edge space or over 200 bytes (a
# config.ini line can't keep them). A saved folder gone moves on to the next name after it.
card=[('Zeta',4),('.Trash',4),('Música ñ',4),('alpha',4),('notes.txt',8),(' Edge',4),('B'*200,4),('C'*201,4),('Unknown',0)]
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',{'FOLDERROOT':'Deleted'},stock_rows=13,sub=PLAY_LIBRARY,cls=lambda:RootMachine(card=card))
assert texts()[6]=='Folder Root: Deleted'
saved=[]
for _ in range(6):
    assert click(6)==[] and [(m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='toolsWriteConfig']==[('Q2POD','FOLDERROOT')]
    saved.append((m.config['FOLDERROOT'],texts()[6]))
assert [v for v,_ in saved]==['Música ñ','Unknown','Zeta','','alpha','B'*200]
assert [t for _,t in saved]==['Folder Root: '+(v or 'Card') for v,_ in saved]; passed()
# Crossfade (crossfade.c): the row shows the saved length while on; an unreadable one is the default.
for config,text in (({'XFADE':'1','XFADESEC':'7'},'Crossfade: 7 s'),({'XFADE':'1','XFADESEC':'15'},'Crossfade: 15 s'),({'XFADE':'1','XFADESEC':'16'},'Crossfade: 5 s'),({'XFADESEC':'7'},'Crossfade: Off')):
    m,rows,texts,*_=settings_page('audioset','scroll_view_playset',config,stock_rows=13)
    assert texts()[0]==text and m.nodes[m.nodes[m.nodes[rows[0]]['children'][0]]['children'][1]].get('name')=='label_xfade'
passed()
# Resume Songs (crossfade.c resume_min): the row shows Q2POD RESUMEMIN, 30 min unless 0 or a five in 20-120.
for config,text in (({},'30 min'),({'RESUMEMIN':'0'},'Off'),({'RESUMEMIN':'120'},'120 min'),({'RESUMEMIN':'125'},'30 min'),
                    ({'RESUMEMIN':'22'},'30 min'),({'RESUMEMIN':'15'},'30 min'),({'RESUMEMIN':'x'},'30 min')):
    m,rows,texts,*_=settings_page('audioset','scroll_view_playset',config,stock_rows=13,sub=PLAY_RESUME)
    assert texts()[0]=='Resume Songs: '+text and m.nodes[m.nodes[m.nodes[rows[0]]['children'][0]]['children'][1]].get('name')=='label_resumemin',config
passed()
# Wheel sensitivity (playback.c wheel_pct, test/playback.py's travel): System → Controls' first row in both
# builds, Q2POD WHEELSENSITIVITY as 1.0.6 saved it, 50% unless a canonical ten in 10-200.
for config,pct in (({},50),({'WHEELSENSITIVITY':'130'},130),({'WHEELSENSITIVITY':'200'},200),({'WHEELSENSITIVITY':'40'},40),({'WHEELSENSITIVITY':'0'},50),
                   ({'WHEELSENSITIVITY':'135'},50),({'WHEELSENSITIVITY':'210'},50),({'WHEELSENSITIVITY':'x'},50)):
    m,rows,texts,icons,click=settings_page('display','scroll_view_display',config,stock_rows=3,sub=3)
    label=m.nodes[m.nodes[rows[0]]['children'][0]]['children'][1]
    assert texts()[0]==f'Wheel Sensitivity: {pct}%' and icons[0]=='system_display' and m.nodes[label]['name']=='label_wheel'
    assert m.nodes[named(m,m.top,'scroll_view_display')]['children'][0]==rows[0],config  # the list's start
passed()
# Hold Return (Q2POD HOLDRETURN; compact_now_playing): Controls' row after Wheel sensitivity,
# Recent unless set; Centre or tap toggles and saves it.
for config,text in (({},'Recent'),({'HOLDRETURN':'1'},'Home')):
    m,rows,texts,icons,click=settings_page('display','scroll_view_display',config,stock_rows=3,sub=3)
    assert texts()[1]=='Hold Return: '+text and icons[1]=='playset_folderjump'
    assert m.nodes[named(m,m.top,'scroll_view_display')]['children'][1]==rows[1],config
assert click(1)==[(0,'Q2POD','HOLDRETURN')] and texts()[1]=='Hold Return: Recent'
assert click(1)==[(1,'Q2POD','HOLDRETURN')] and texts()[1]=='Hold Return: Home'
passed()
# Wheel QS is gone: a saved Q2POD WHEELQS=1 is a key nobody reads, no row and nothing written.
m,rows,texts,icons,click=settings_page('display','scroll_view_display',{'WHEELQS':'1'},stock_rows=3,sub=3)
assert 'Wheel QS' not in texts() and texts()[:2]==['Wheel Sensitivity: 50%','Hold Return: Recent'] and click(1)==[(1,'Q2POD','HOLDRETURN')]; passed()
# Its row opens stock's Boot volume page re-dressed (crossfade.c): titled, no switch, the percent
# beside the slider, which runs 10-200 in tens. The wheel and +/- step 10%, live, the slider snaps to a ten, a drag
# is live, nothing is saved until the page closes, and Centre goes back (edit_key, as on Brightness).
m,rows,texts,icons,click=settings_page('display','scroll_view_display',stock_rows=3,sub=3)
display_page=m.top; m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
assert click(0)==[] and m.top!=display_page and m.nodes[m.top]['name']=='bootvol_page'
assert m.nodes[m.title]['text']=='Wheel Sensitivity' and m.nodes[m.switch]['visible']==0 and m.nodes[m.vol]['text']=='50%'
assert m.nodes[named(m,m.top,'view_bootvol')]['visible']==1 and m.nodes[named(m,m.top,'view_bootvol')]['enable']==1  # touch (#140)
def press(w,kind=O['EVT_CLICK']):
    m.calls=[]; f,ctx=m.handler(w,kind); assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
    return [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']
def turn(key=O['KEY_NEXT']):
    assert m.call(key)==11; return [(c[1],m.text(c[2]),m.text(c[3])) for c in m.calls if c[0]=='write_int_config']
W='Q2POD','WHEELSENSITIVITY'
assert turn()==[] and m.nodes[m.vol]['text']=='60%' and texts()[0]=='Wheel Sensitivity: 60%'
assert turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='50%' and turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='40%' and turn()==[]  # 50% is the default, not the bottom
assert press(m.add)==[] and m.nodes[m.vol]['text']=='60%' and texts()[0]=='Wheel Sensitivity: 60%'
assert press(m.dec)==[] and texts()[0]=='Wheel Sensitivity: 50%'
m.nodes[m.slider]['value']=3; assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and m.nodes[m.vol]['text']=='10%' and press(m.dec)==[] and turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='10%'  # 10% is the bottom
m.nodes[m.slider]['value']=127; assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and m.nodes[m.vol]['text']=='130%'
m.nodes[m.slider]['value']=300; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and m.nodes[m.vol]['text']=='200%'
assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and press(m.add)==[] and turn()==[] and m.nodes[m.vol]['text']=='200%'
m.nodes[m.slider]['value']=163; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and press(m.slider,O['EVT_VALUE_CHANGED'])==[] and m.nodes[m.vol]['text']=='160%'
m.echoes=0; m.nodes[m.slider]['value']=157; assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and m.echoes==1  # its snap to 160 echoes
m.nodes[m.slider]['value']=300; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and press(m.add)==[]
assert texts()[0]=='Wheel Sensitivity: 200%' and m.nodes[m.switch]['visible']==0
assert m.confirm()==11 and [c[0] for c in m.calls].count('navigator_back')==1
assert press(m.top,O['EVT_DESTROY'])==[(200,*W)]; passed()  # the page goes: the one change, once
# Both pages and every room write the same width key.
for room in ('4','3','7'):
    m=RoomMachine()
    steps=[(130,19),(135,9),(140,20)] if room=='3' else [(115,7),(120,18),(125,8)]
    for sub,(start,saved) in zip([PLAY_CHANNELS,PLAY_DSE,PLAY_CHANNELS],steps):
        m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',{'SURROUND':'1','DSEXROOM':room},stock_rows=13,sub=sub,cls=lambda:m)
        m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
        assert row_text(m,rows[2])==f'Stereo Width: {start}%'
        assert click(2)==[] and m.nodes[m.title]['text']=='Stereo Width' and m.nodes[m.vol]['text']==f'{start}%'
        assert turn()==[] and row_text(m,rows[2])==f'Stereo Width: {start+5}%'
        assert press(m.top,O['EVT_DESTROY'])==[(saved,'Q2POD','STEREOWIDTH')]
passed()
# Auto reuses the slider without changing the percentage or the other room.
for room,sub,key,word in [('4',PLAY_DSE,'DSESTBIAS',studio_preset),('3',PLAY_CHANNELS,'DSEFBIAS',spatial_preset)]:
    cfg={'SURROUND':'1','DSEXROOM':room,'WIDTHMODE':'2','STEREOWIDTH':'9','DSECONTRAST':str(int(room=='3')),
         'DSESTDSP':'21','DSEFDSP':'147',key:'11'}
    m,rows,texts,_,click=settings_page('audioset','scroll_view_playset',cfg,stock_rows=13,sub=sub,cls=RoomMachine)
    m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
    assert row_text(m,rows[2])=='Auto Width Bias: -1'
    assert click(2)==[] and m.nodes[m.title]['text']=='Auto Width Bias' and m.nodes[m.vol]['text']=='-1'
    assert turn()==[] and m.get(m.flag)==word and m.nodes[m.vol]['text']=='0'
    assert press(m.add)==[] and m.get(m.flag)==word|(1<<16) and row_text(m,rows[2])=='Auto Width Bias: +1'
    m.nodes[m.slider]['value']=0
    assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and m.get(m.flag)==word|(20<<16)
    assert turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='-10'
    assert press(m.top,O['EVT_DESTROY'])==[(20,'Q2POD',key)]
passed()
# Resume Songs' row opens the same page: no switch, Off below 20, then 20-120 min in fives, live, saved
# as the page closes; Centre goes back.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_RESUME)
m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
assert click(0)==[] and m.nodes[m.top]['name']=='bootvol_page' and m.nodes[m.title]['text']=='Resume Songs'
assert m.nodes[m.switch]['visible']==0 and m.nodes[m.vol]['text']=='30 min'
R='Q2POD','RESUMEMIN'
assert turn()==[] and m.nodes[m.vol]['text']=='35 min' and texts()[0]=='Resume Songs: 35 min'
assert press(m.dec)==[] and turn(O['KEY_PREV'])==[] and turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='20 min'
assert turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='Off' and texts()[0]=='Resume Songs: Off'
assert turn(O['KEY_PREV'])==[] and press(m.add)==[] and m.nodes[m.vol]['text']=='20 min'  # Off is the bottom; up from it is 20
m.nodes[m.slider]['value']=63; assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and m.nodes[m.vol]['text']=='65 min'
m.nodes[m.slider]['value']=300; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and m.nodes[m.vol]['text']=='120 min'
assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and turn()==[]
m.nodes[m.slider]['value']=15; assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and texts()[0]=='Resume Songs: Off'
assert m.confirm()==11 and [c[0] for c in m.calls].count('navigator_back')==1
assert press(m.top,O['EVT_DESTROY'])==[(0,*R)]  # the page goes: 30 min to Off, once
# A page closed mid-drag saves the dragged value once, as it closes.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',stock_rows=13,sub=PLAY_RESUME)
m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
assert click(0)==[]
m.nodes[m.slider]['value']=53; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and texts()[0]=='Resume Songs: 55 min'
assert press(m.top,O['EVT_DESTROY'])==[(55,*R)] and texts()[0]=='Resume Songs: 55 min'; passed()
# Crossfade's row opens it with its switch: Off or XF_MIN..XF_MAX s. Every change is live; the close
# saves the keys that changed. Off hides Smooth Crossfade without clearing its switch.
m,rows,texts,icons,click=settings_page('audioset','scroll_view_playset',{'XFADESMOOTH':'1'},stock_rows=13)
assert not m.nodes[rows[1]]['visible']
m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
assert click(0)==[] and m.nodes[m.title]['text']=='Crossfade' and m.nodes[m.vol]['text']=='Off'
X=lambda on,sec: [(on,'Q2POD','XFADE'),(sec,'Q2POD','XFADESEC')]
# Leaving Off turns stock's Gapless on, as its row does: saved and set through mclSetGaplessMode (a stub
# here, so the byte is set as it would set it), and later turns on save nothing more.
m.byte(O['MCL_GAPLESS'],0)
m.nodes[m.slider]['value']=7; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[(1,'PLAYSET','GAPLESS')] and m.nodes[m.vol]['text']=='7 s'
assert m.nodes[rows[1]]['visible'] and switch_image(m,rows[1])=='switch_on'
assert [c[1] for c in m.calls if c[0]=='mclSetGaplessMode']==[1]; m.byte(O['MCL_GAPLESS'],1)
m.nodes[m.slider]['value']=9; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and press(m.slider,O['EVT_VALUE_CHANGED'])==[]
assert texts()[0]=='Crossfade: 9 s' and press(m.switch)==[] and m.nodes[m.vol]['text']=='Off'
assert not m.nodes[rows[1]]['visible']
assert press(m.add)==[] and turn()==[] and m.nodes[m.vol]['text']=='2 s'  # up from Off is XF_MIN, 1 s
assert m.nodes[rows[1]]['visible'] and switch_image(m,rows[1])=='switch_on'
m.nodes[m.slider]['value']=0; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and m.nodes[m.vol]['text']=='Off'
assert not m.nodes[rows[1]]['visible']
assert press(m.top,O['EVT_DESTROY'])==[(2,'Q2POD','XFADESEC')]  # Off as it opened: only the length is new
passed()
# Night Shift (nightshift.c): after Smart Awake on Display; Q2POD NIGHTSHIFT and NIGHTK, 3400K unless a hundred in 2000-5000.
for config,text in (({},'Off'),({'NIGHTSHIFT':'1'},'3400K'),({'NIGHTSHIFT':'1','NIGHTK':'2700'},'2700K'),({'NIGHTSHIFT':'1','NIGHTK':'5000'},'5000K'),
                    ({'NIGHTSHIFT':'1','NIGHTK':'2750'},'3400K'),({'NIGHTSHIFT':'1','NIGHTK':'6500'},'3400K'),({'NIGHTK':'2000'},'Off')):
    m,rows,texts,icons,click=settings_page('display','scroll_view_display',config,stock_rows=3)
    label=m.nodes[m.nodes[rows[1]]['children'][0]]['children'][1]
    assert texts()[1]=='Night Shift: '+text and icons[1]=='display_backlight' and m.nodes[label]['name']=='label_nightmenu',config
    assert m.nodes[named(m,m.top,'scroll_view_display')]['children'][3]==rows[1],config  # after Smart Awake
passed()
# Its row opens Display's page again as Night Shift's: the row that opens the slider page, then
# Auto's two times, 19:00 and 7:00 unless Q2POD NIGHTFROM and NIGHTUNTIL hold one (the clock's digits).
m,rows,texts,icons,click=settings_page('display','scroll_view_display',stock_rows=3)
m.calls=[]; f,ctx=m.handler(m.nodes[rows[1]]['children'][0],O['EVT_CLICK'])
assert f==payload_syms['display_open']
night_sub=ctx
for config,hours in (({},('7:00 PM','7:00 AM')),({'NIGHTFROM':'2235','NIGHTUNTIL':'600'},('10:35 PM','6:00 AM')),({'NIGHTFROM':'2400','NIGHTUNTIL':'x'},('7:00 PM','7:00 AM'))):
    m,rows,texts,icons,click=settings_page('display','scroll_view_display',config,stock_rows=3,sub=night_sub)
    assert texts()==['Night Shift: Off','Auto From: '+hours[0],'Auto Until: '+hours[1]] and icons==['display_backlight']*3,config
    assert [m.nodes[m.nodes[m.nodes[r]['children'][0]]['children'][1]]['name'] for r in rows]==['label_night','label_nightfrom','label_nighttill']
passed()
# Its row opens the same page with its switch, Off. The switch turns it on and off; the wheel, +/- and
# the slider step 100K, warmer to the right, a move turning it on; each change repaints the whole screen
# at once, a drag's every step too, and nothing is saved until the page closes.
m,rows,texts,icons,click=settings_page('display','scroll_view_display',stock_rows=3,sub=night_sub)
m.stack=[m.top]; m.nodes[m.wm]=dict(type='window_manager',name='',children=m.stack,visible=1)
assert click(0)==[] and m.nodes[m.top]['name']=='bootvol_page' and m.nodes[m.title]['text']=='Night Shift'
assert m.nodes[m.switch]['visible']!=0 and m.nodes[m.vol]['text']=='Off'
N,K=('Q2POD','NIGHTSHIFT'),('Q2POD','NIGHTK')
def repaints(): return [c[1:3] for c in m.calls if c[0]=='widget_invalidate_force']==[(m.wm,0)]
assert press(m.switch)==[] and repaints() and m.nodes[m.vol]['text']=='3400K' and texts()[0]=='Night Shift: 3400K'
assert m.nodes[m.switch]['image']=='switch_on'
assert turn()==[] and repaints() and m.nodes[m.vol]['text']=='3300K'
assert turn(O['KEY_PREV'])==[] and press(m.add)==[] and press(m.dec)==[] and m.nodes[m.vol]['text']=='3400K'
m.nodes[m.slider]['value']=30; assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and turn()==[] and press(m.add)==[] and m.nodes[m.vol]['text']=='2000K'
m.nodes[m.slider]['value']=10; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and repaints() and texts()[0]=='Night Shift: 4000K'
m.nodes[m.slider]['value']=0; assert press(m.slider,O['EVT_VALUE_CHANGING'])==[] and repaints() and texts()[0]=='Night Shift: 5000K'
assert press(m.slider,O['EVT_VALUE_CHANGED'])==[] and turn(O['KEY_PREV'])==[]
# The switch cycles Off, On and Auto; a move in Auto keeps Auto.
assert texts()[0]=='Night Shift: 5000K' and press(m.switch)==[] and repaints() and m.nodes[m.vol]['text']=='Auto'
assert texts()[0]=='Night Shift: Auto' and m.nodes[m.switch]['image']=='switch_on'
assert turn()==[] and texts()[0]=='Night Shift: Auto' and turn(O['KEY_PREV'])==[] and m.nodes[m.vol]['text']=='Auto'
assert press(m.switch)==[] and repaints() and m.nodes[m.vol]['text']=='Off'
assert texts()[0]=='Night Shift: Off' and m.nodes[m.switch]['image']=='switch_off'
assert turn(O['KEY_PREV'])==[] and texts()[0]=='Night Shift: 5000K'  # at an end too
assert press(m.switch)==[] and press(m.switch)==[]
assert turn()==[] and texts()[0]=='Night Shift: 4900K'  # a move turns it on
assert press(m.top,O['EVT_DESTROY'])==[(1,*N),(4900,*K)]; passed()  # the page goes: what changed, once
# The tint (nightshift.c night_end, stock lcd_end_frame calling it): on, as boot read it, the first
# normal frame's paint gives the screen's lcd night_end, reading no setting. Each frame warms the
# pixels drawn in its rect (alpha not 0xf7): red kept, green and blue scaled, alpha 0xf7; one
# already warmed, and any outside the rect, stay. Rows not w pixels long, a layout stock's lcd never
# has, are left as drawn. Off gives stock's end_frame back.

def pixels(m,fb,n): return [m.get(fb+4*i) for i in range(n)]
m,fb,end=tint_machine({'NIGHTSHIFT':'1'}); before=pixels(m,fb,32)
assert ('Q2POD','NIGHTSHIFT') in [r[1:3] for r in m.config_reads]; reads=len(m.config_reads)
m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0)
assert m.get(m.lcd+0x7c)==payload_syms['night_end'] and len(m.config_reads)==reads and tint_frame(m)==[m.lcd]
inside={y*8+x for y in (1,2) for x in (2,3,4)}-{1*8+3}
assert pixels(m,fb,32)==[warmed(c) if i in inside else c for i,c in enumerate(before)]
once=pixels(m,fb,32); assert tint_frame(m)==[m.lcd] and pixels(m,fb,32)==once  # nothing warmed twice
m.word(fb+4*(2*8+2),0xff808080); assert tint_frame(m)==[m.lcd] and m.get(fb+4*(2*8+2))==warmed(0xff808080); passed()  # drawn again
# Stock's own image pixel (0x6cc4d0 from an RGBA image, 0x6c90f0 a BGRA one: dst, src, alpha, premultiplied) drawn
# over a warmed row, a source pixel of each alpha: every one stock touches comes out warmed, once. It copies a
# source above 0xf8 alpha and all, so the mark is below that: at 0xfe the icons' rims (alpha 0xfe) stayed bright.
for pixel in (0x6cc4d0,0x6c90f0):
    m,fb,end=tint_machine({'NIGHTSHIFT':'1'},w=256,h=1)
    for off,v in ((0xf8,0),(0xfc,0),(0x100,256),(0x104,1)): m.word(m.lcd+off,v)
    m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0); tint_frame(m); under=pixels(m,fb,256)
    src=m.alloc(4)
    for a in range(256): m.word(src,a<<24|0x30a0ff); m.call(address=pixel,args=(fb+4*a,src,0xff,0),gap=0)
    drawn=pixels(m,fb,256); assert drawn[0]==under[0] and all(d!=u for d,u in zip(drawn[1:],under[1:]))
    tint_frame(m); assert pixels(m,fb,256)==drawn[:1]+[warmed(c) for c in drawn[1:]],pixel
    once=pixels(m,fb,256); tint_frame(m); assert pixels(m,fb,256)==once
passed()
m.calls=[]; m.call(address=payload_syms['night_set'],args=(0,3400,0,0),gap=0)
assert m.get(m.lcd+0x7c)==end and [c[1:3] for c in m.calls if c[0]=='widget_invalidate_force']==[(m.wm,0)]
m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0)
assert m.get(m.lcd+0x7c)==end; passed()  # off: the next paint leaves it
for row in (4,9):  # rows of h (rotated), padded rows
    m,fb,end=tint_machine({'NIGHTSHIFT':'1'},row=row); before=pixels(m,fb,32)
    m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0)
    assert tint_frame(m)==[m.lcd] and pixels(m,fb,32)==before,row
passed()
for config,kw in (({},{}),({'NIGHTSHIFT':'1'},{'mode':4}),({'NIGHTSHIFT':'1'},{'fmt':5})):  # off; an offline canvas; not BGRA
    m,fb,end=tint_machine(config,**kw); m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0)
    assert m.get(m.lcd+0x7c)==end,(config,kw)
passed()
# Auto (NIGHTSHIFT 2) warms the screen in Light Mode's dark hours, 19:00 to 7:00. Booted by day (the mock's
# clock is 18:14) a paint leaves the lcd alone; the crossing (clock_show's night_clock) repaints the screen and
# the next paint takes it, warmed as On's; the same hour again changes nothing, and day gives stock's
# end_frame back. Booted in the dark hours it starts warm; off while the clock can't be read.
m,fb,end=tint_machine({'NIGHTSHIFT':'2'}); before=pixels(m,fb,32)
m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0); assert m.get(m.lcd+0x7c)==end
m.calls=[]; m.call(address=payload_syms['night_clock'],args=(1,0,0,0),gap=0)
assert [c[1:3] for c in m.calls if c[0]=='widget_invalidate_force']==[(m.wm,0)]
m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0)
assert m.get(m.lcd+0x7c)==payload_syms['night_end'] and tint_frame(m)==[m.lcd]
assert pixels(m,fb,32)==[warmed(c) if i in inside else c for i,c in enumerate(before)]
m.calls=[]; m.call(address=payload_syms['night_clock'],args=(1,0,0,0),gap=0)
assert m.get(m.lcd+0x7c)==payload_syms['night_end'] and not m.calls
m.call(address=payload_syms['night_clock'],args=(0,0,0,0),gap=0); assert m.get(m.lcd+0x7c)==end; passed()
for clock,hooked in (((22,0),True),((6,59),True),((7,0),False),('localtime',False)):
    m,fb,end=tint_machine({'NIGHTSHIFT':'2'},clock=clock); m.call(address=payload_syms['night_paint'],args=(m.canvas,0,0,0),gap=0)
    assert (m.get(m.lcd+0x7c)==payload_syms['night_end'])==hooked,clock
passed()
# Options sits between the switch and Scan now, above both device lists.
m,rows,texts,icons,click=settings_page('btrows','scroll_view_bluetooth',stock_rows=7)
assert texts()==['Bluetooth Options'] and m.get(rows[0]+O['W_H'])==78
assert m.nodes[m.settings_view]['children']==[m.entries[0],rows[0],*m.entries[4:]]
f,bt_sub=m.handler(m.nodes[rows[0]]['children'][0],O['EVT_CLICK'])
assert f==payload_syms['display_open']
# Bluetooth Options uses Display's page. Stock builds Quality, and the four switches keep their keys.
m,rows,texts,icons,click=settings_page('display','scroll_view_display',sub=bt_sub)
assert [c[2] for c in m.calls if c[0]=='btmenu_setting_row_build']==[2]
names=['Resume on Connect','Control Device Volume','Receive Audio','Auto Reconnect']
assert len(rows)==4 and icons==[None]*4 and texts()==names
for k,row in enumerate(rows):
    kids=m.nodes[m.nodes[row]['children'][0]]['children']  # the label and its switch
    assert len(kids)==2 and m.get(kids[0]+O['W_X'])==10
    assert switch_image(m,row)==('switch_on' if k>=2 else 'switch_off')
    assert m.nodes[m.settings_view]['children'].index(row)==1+k
assert click(0)==[(1,'Q2POD','RESUME')] and switch_image(m,rows[0])=='switch_on'
assert click(0)==[(0,'Q2POD','RESUME')] and switch_image(m,rows[0])=='switch_off'
assert click(1)==[(1,'Q2POD','BTVOLLINK')] and switch_image(m,rows[1])=='switch_on'
assert click(1)==[(0,'Q2POD','BTVOLLINK')] and switch_image(m,rows[1])=='switch_off'
assert click(2)==[(0,'Q2POD','BTRECEIVE')] and switch_image(m,rows[2])=='switch_off'
assert m.toasts[-1][3]=='Turn Bluetooth off and on to apply'  # bluealsa's A2DP Sink changes at its next start
assert click(2)==[(1,'Q2POD','BTRECEIVE')] and switch_image(m,rows[2])=='switch_on'
assert click(3)==[(0,'Q2POD','BTAUTO')] and switch_image(m,rows[3])=='switch_off'
assert click(3)==[(1,'Q2POD','BTAUTO')] and switch_image(m,rows[3])=='switch_on'
assert texts()==names; passed()
m,rows,texts,*_=settings_page('display','scroll_view_display',{'RESUME':'1','BTVOLLINK':'1','BTRECEIVE':'0','BTAUTO':'0'},sub=bt_sub)
assert [switch_image(m,r) for r in rows]==['switch_on','switch_on','switch_off','switch_off']; passed()
m,rows,*_=settings_page('btrows','scroll_view_bluetooth',stock_rows=1,bt=0)  # just the switch
assert rows==[]; passed()
