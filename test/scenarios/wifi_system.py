"""Smart Wi-Fi's radio waits, DLNA, the boot logo, Boot to, System settings' rows and Languages."""
from q2emu import *
from langpack import read_table

# A radio that can't come back (stock's own gate shut: the first scan not taken) still runs the press
# SMART_CONNECT_MS on, unheld, so it fails as without Smart Wi-Fi instead of waiting again.
m=SmartRadio(); m.config['TOKEN']='t'; m.poll(1); m.poll(SW_IDLE); assert m.flag()==0
m.byte(syms['wifi_initstatus'],2); m.windows('localmusic_page')
assert m.call(address=payload_syms['upload_scrobbles'],args=(0,0,0,0),gap=0)==0 and m.toasts[-1][3]==SW_WAIT and m.flag()==0
m.advance(SW_CONNECT-500); assert m.toasts[-1][3]==SW_WAIT
m.advance(500); assert m.toasts[-1][3]=='Connect to Wi-Fi first' and not m.timers and not m.threads
m.advance(SW_CONNECT); assert m.toasts[-1][3]=='Connect to Wi-Fi first' and not m.timers; passed()
# A source app's station started before the link waits for it too before q2video runs, the local track stopped at
# the press.
m=SmartRadio(); m.poll(1); m.poll(SW_IDLE); m.top=m.node('window','home_page'); m.forked=4343
assert stations(m)==1; np=m.top; assert m.nodes[np]['name']=='sourcenp_page' and 'fork' not in [c[0] for c in m.calls]
assert 'player_stop' in [c[0] for c in m.calls]  # the local track stops now, not once the station starts
m.advance(500); assert m.labels(np)[4]=='Connecting…'
m.poll(); assert 'fork' not in [c[0] for c in m.calls]
m.link=1; m.poll(); assert [c[0] for c in m.calls].count('fork')==1; passed()

# Run stock's DLNA scheduler and service wrappers, stopping at the renderer library.
class Dlna(SmartMixin,MsgMachine):
    def __init__(self):
        super().__init__(smart=None)
        self.handlers.pop(syms['dmrStopService'])
        self.mock('startRenderer','stopRenderer','setDMRInfo','networkGetIPAddr','dlnaRenderFetchMessage','mclGetDlnaStopFlag')
        self.byte(syms['g_dlnaflag'],1); self.ip=b'192.0.2.1'
    def hook(self,u,address,size,unused):
        if address==syms['networkGetIPAddr']:
            u.mem_write(u.reg_read(REGS[1]),(self.ip or b'0.0.0.0')+b'\0')
            return self.returns(bool(self.ip),clobber=True)
        if address==syms['startRenderer']: self.started=self.text(u.reg_read(REGS[0])),u.reg_read(REGS[1])
        return super().hook(u,address,size,unused)
    def poll(self,link):
        self.link=link
        assert self.call(address=syms['dmr_mainscheduling'],gap=0)==0
        return [c[0] for c in self.calls]

m=Dlna(); m.ip=b''  # the monitor still says connected after the address has gone
assert 'startRenderer' not in m.poll(1) and not m.get(syms['dmr_serverflag'])
assert 'stopRenderer' not in m.poll(0) and not m.threads
m.ip=b'192.0.2.2'; assert 'startRenderer' in m.poll(1) and m.started==('192.0.2.2',55588); passed()

m=Dlna(); assert m.poll(1).count('startRenderer')==1
assert 'stopRenderer' not in m.poll(0) and len(m.threads)==1 and not m.get(syms['dmr_serverflag'])
assert not m.poll(1) and not m.poll(0) and not m.poll(1)  # new network before the old receiver exits
m.call(address=syms['dmr_servicestop'],gap=0); assert not m.calls  # Standby can't stop it twice
m.counted(); assert [c[0] for c in m.calls]==['stopRenderer']
assert m.poll(1).count('startRenderer')==1 and 'startRenderer' not in m.poll(1); passed()
m.byte(syms['g_dlnaflag'],0); assert m.poll(1)==['stopRenderer'] and not m.threads; passed()  # the user's switch

m=Dlna(); m.poll(1); m.thread_fails=True
assert 'stopRenderer' not in m.poll(0) and not m.threads
assert m.poll(1)==['pthread_create']  # retry even with the new link up
m.thread_fails=False; m.thread_first=True  # the worker can finish before pthread_create returns
assert m.poll(1).count('stopRenderer')==1 and 'startRenderer' in m.poll(1); passed()
m.call(address=syms['dmr_servicestop'],gap=0)
assert [c[0] for c in m.calls]==['stopRenderer'] and not m.get(syms['dmr_serverflag']); passed()

m=Dlna(); m.poll(1); m.poll(0); m.byte(syms['g_dlnaflag'],0)
assert not m.poll(1); m.counted()
assert not m.poll(1) and not m.get(syms['dmr_serverflag']); passed()  # switched off during the join

# Boot logo: a card mount (boot, USB storage's end) starts a thread that keeps the card's logo as the
# splash's /mnt/data copy; the poll toasts its failure. The thread is run here once the poll starts it.

LOGO_BAD,LOGO_FAIL='Boot logo must be a 320x375 JPEG','Could not save boot logo'
LOGO_SEEN='/mnt/data/boot-logo.bad'  # the refused card file's size and mtime: told once

m=LogoMachine({LOGO_SRC:jpg(320,375)})
assert m.sync()==1 and m.files[LOGO_DST]==jpg(320,375) and m.renames==1 and LOGO_DST+'.tmp' not in m.files and not m.toasts; passed()
assert m.sync()==0 and m.renames==1; passed()  # still mounted: no edge, no sync
assert m.sync(False)==0 and m.sync()==1 and m.renames==1 and not m.toasts; passed()  # remounted, the same bytes: no write
m.files[LOGO_SRC]=jpg(320,375,pad=1); m.sync(False); m.sync(); assert m.files[LOGO_DST]==jpg(320,375,pad=1) and m.renames==2; passed()
del m.files[LOGO_SRC]; m.sync(False); m.sync(); assert LOGO_DST not in m.files and not m.toasts; passed()  # gone: the stock logo
m=LogoMachine(); assert m.sync()==1 and LOGO_DST not in m.files and not m.toasts and not m.execs; passed()
for bad in (jpg(375,375),jpg(320,375,n=1),jpg(320,375,sof=0xc2),jpg(320,375,bits=12),jpg(320,375,pad=512*1024),jpg(0,375),
            b'\xff\xd8\xff\xda\x00\x02',jpg(320,375)[:12],b'not a jpeg',b''):
    m=LogoMachine({LOGO_SRC:bad,LOGO_DST:b'old'}); m.sync()
    assert m.files[LOGO_DST]==b'old' and m.toasts==[LOGO_BAD] and not m.execs,bad[:16]
    assert not m.renames and LOGO_SEEN not in m.files,bad[:16]; passed()  # the emulator's stat fails: nothing recorded
    m.sync(False); m.sync(); assert m.toasts==[LOGO_BAD]*2,bad[:16]; passed()  # so a remount reports it again
m=LogoMachine({LOGO_SRC:jpg(375,320)}); m.child=True; m.sync()
assert m.exits==[127] and LOGO_DST not in m.files and m.execs==[['/usr/bin/ffmpeg','/usr/bin/ffmpeg','-nostdin','-v','quiet','-i',LOGO_SRC,'-vf','transpose=1','-pix_fmt',
                  'yuvj444p','-q:v','2','-f','mjpeg','-y',LOGO_ROT]],m.execs; passed()
m=LogoMachine({LOGO_SRC:jpg(375,320)}); m.rotated=jpg(320,375,pad=2); m.sync()
assert not m.execs and not m.exits
assert m.files[LOGO_DST]==m.rotated and LOGO_ROT not in m.files and not m.toasts; passed()
for rotated in (None,jpg(375,320)):  # ffmpeg failed, or wrote something else
    m=LogoMachine({LOGO_SRC:jpg(375,320),LOGO_DST:b'old'}); m.rotated=rotated; m.sync()
    assert m.files[LOGO_DST]==b'old' and m.toasts==[LOGO_BAD]; passed()
for failure in ('fopen','fwrite','fclose','rename'):
    m=LogoMachine({LOGO_SRC:jpg(320,375),LOGO_DST:b'old'}); m.failure=failure; m.sync()
    assert m.files[LOGO_DST]==b'old' and LOGO_DST+'.tmp' not in m.files and m.toasts==[LOGO_FAIL],failure; passed()
print('Boot logo: mount edges, validation, rotation, unchanged bytes and failed writes passed.')

# System boot row: regular-file gating, persisted choice and transactional failures.

for value,expected in ((None,'Q2 Pod'),(b'bad','Q2 Pod'),(b'q2pod','Q2 Pod'),(b'beat','Beat'),
                       (b'beat\n','Beat'),(b'beat\0bad','Q2 Pod')):
    m,button,label=boot_row(value)
    assert m.nodes[label]['text']=='Boot to: '+expected
    toggle_boot(m,button)
    next_value=b'beat' if expected=='Q2 Pod' else b'q2pod'
    assert m.files['/mnt/data/boot-target']==next_value
    assert m.nodes[label]['text']=='Boot to: '+('Beat' if next_value==b'beat' else 'Q2 Pod')
    restarted,_,l=boot_row(next_value); assert restarted.nodes[l]['text']==m.nodes[label]['text']
    passed()
boot_row(app=False); passed()
for failure in ('fopen','fwrite','fflush','fsync','fclose','rename'):
    m,button,label=boot_row(b'beat'); m.failure=failure
    toggle_boot(m,button)
    assert m.files['/mnt/data/boot-target']==b'beat' and m.nodes[label]['text']=='Boot to: Beat'
    assert '/mnt/data/boot-target.tmp' not in m.files
    assert any(c[0]=='navigator_to_with_context' for c in m.calls)
    passed()
m,button,label=boot_row(); m.files.pop(BOOT_APP); toggle_boot(m,button)  # the app gone from the card: nothing saved
assert m.nodes[label]['text']=='Boot to: Q2 Pod' and '/mnt/data/boot-target' not in m.files; passed()
# Wheel centre reaches Boot to through the existing selection/dispatch path.
m,button,label=boot_row(); view=m.nodes[m.top]['children'][0]; view=m.nodes[view]['children'][0]
m.paint(view)
for _ in range(6): m.call()  # stock's two, our four, then Boot to
assert m.confirm()==11 and m.dispatched()[0][1]==button; passed()
# System keeps Language conditional and hides stock's rows 5–9, including Certification (now in About).
for mode in (0o100755,0):
    m=BootMachine({}); m.rockbox_mode=mode; m.restack=True
    m.handlers[int(manifest['patch_symbols']['stock_systemset_trampoline'],16)]='stock_systemset'
    entries=[m.entry(0) for _ in range(10)]
    view=m.node('scroll_view','scroll_view_sysset',entries.copy())
    m.top=m.node('window','sysset_page',[m.node('list_view','list_view_sysset',[view])])
    assert m.call(address=HOOKS['systemset_sysset_page_init'][0],args=(m.top,5,0,0),gap=0)==0
    kids=m.nodes[view]['children']; assert len(kids)==16
    assert [kids.index(e) for e in entries]==[7,0,1,2,5,11,12,13,14,15]
    assert [m.nodes[e]['visible'] for e in entries]==[0,1,1,1,1,0,0,0,0,0]
    assert sum(m.nodes[r]['visible'] for r in kids)==10
    appearance,controls,date,update,reset,about=(m.nodes[kids[i]]['children'][0] for i in (3,4,6,8,9,10))
    for b,text,sub in ((appearance,'Appearance',1),(controls,'Controls',3)):
        assert m.nodes[m.nodes[b]['children'][1]]['text']==text
        assert m.handler(b,O['EVT_CLICK'])==(payload_syms['display_open'],sub)
    for b,key,page in ((date,'system_time','systemset/datetime_page'),(update,'system_update','systemset/fwupdate_page'),(reset,'system_reset','systemset/reset_page'),(about,'system_about','systemset/about_page')):
        f,ctx=m.handler(b,O['EVT_CLICK']); assert m.nodes[m.nodes[b]['children'][1]]['text']==key and m.nodes[m.nodes[b]['children'][0]]['image']==key
        m.calls=[]; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0 and m.opened[-1]==(page,None),key
    passed()
# Language: a card app whose q2app says lang=1 shows the row; its page lists English and each table by its own name, the
# one in use ticked; a pick copies the table to /mnt/data, names it in config.ini and restarts, and the next start's
# texts are its, by key and English, Q2 Pod's own by English alone.
LANG_COPY='/mnt/data/q2-lang-de.tsv'
LANG_CARD={'/mnt/mmc/.langs/q2app':b'name=Languages\nhidden=1\nlang=1\n',
           '/mnt/mmc/.langs/lang/de.tsv':'# Deutsch\nmsg_saved\tSaved\tGespeichert\nsystem_netservice\tNetwork\tNetzwerk\nsystem_reset\tReset Settings\tZurücksetzen\nRestart to apply?\tRestart to apply?\tNeu starten?\n'.encode()}
class LangMachine(BootMachine):
    answer=10  # the confirm's OK
    stock=dict(read_table((B/'strings/en_US.bin').read_bytes()),msg_saved='Saved',msg_gone='Gone')
    def hook(self,u,address,size,unused):
        if address==syms['navigator_to_with_context'] and self.text(u.reg_read(REGS[0]))=='dialog/confirminfo_dialog':
            self.opened.append(('dialog/confirminfo_dialog',self.text(u.reg_read(REGS[1])+8))); self.returns(self.answer); return
        if address==int(manifest['patch_symbols']['stock_locale_tr_trampoline'],16):
            key=u.reg_read(REGS[1]); self.returns(self.string(self.stock[self.text(key)]) if self.text(key) in self.stock else key); return
        return super().hook(u,address,size,unused)
def lang_machine(files=LANG_CARD,config={}):
    m=LangMachine(dict(files)); m.config.update(config); m.restack=True
    m.mock('fflush@GLIBC_2.0','fsync@GLIBC_2.0','fileno@GLIBC_2.0','unlink@GLIBC_2.0')
    m.scope_tree={'/mnt/mmc':[('.langs',4),('.other',4)],'/mnt/mmc/.langs/lang':[('de.tsv',8),('notes.txt',8)]}
    m.handlers[payload_syms['stock_reboot_trampoline']]='stock_reboot'  # past ringnav_reboot's save
    for hook in ('systemset','language'):
        m.handlers[int(manifest['patch_symbols'][f'stock_{hook}_trampoline'],16)]='stock_'+hook
    return m
def lang_page(m):
    stock=[m.entry(0) for _ in range(12)]
    view=m.node('scroll_view','scroll_view_language',stock.copy())
    m.top=m.node('window','language_page',[m.node('list_view','list_view_language',[view])])
    assert m.call(address=HOOKS['systemset_language_page_init'][0],args=(m.top,5,0,0),gap=0)==0 and m.calls[0][:3]==('stock_language',m.top,5)
    buttons=[m.nodes[r]['children'][0] for r in m.nodes[view]['children']]
    assert not set(m.nodes[view]['children'])&set(stock)
    return buttons,[(m.nodes[m.nodes[b]['children'][0]]['image'],m.nodes[m.nodes[b]['children'][1]]['text']) for b in buttons]
for files,shown in ((LANG_CARD,1),({k:v for k,v in LANG_CARD.items() if k.endswith('q2app')},0),({},0)):
    m=lang_machine(files)
    entries=[m.entry(0) for _ in range(10)]
    view=m.node('scroll_view','scroll_view_sysset',entries.copy())
    m.top=m.node('window','sysset_page',[m.node('list_view','list_view_sysset',[view])])
    assert m.call(address=HOOKS['systemset_sysset_page_init'][0],args=(m.top,5,0,0),gap=0)==0
    assert m.nodes[entries[0]]['visible']==shown,files; passed()
m=lang_machine(); buttons,rows=lang_page(m)
assert rows==[('select','English'),('unselect','Deutsch')],rows  # notes.txt no table, .other no q2app
f,ctx=m.handler(buttons[0],O['EVT_CLICK']); m.calls=[]; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert not m.opened and not any(c[0]=='stock_reboot' for c in m.calls)  # English is in use: nothing
m.answer=0; f,ctx=m.handler(buttons[1],O['EVT_CLICK']); m.calls=[]; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert m.opened==[('dialog/confirminfo_dialog','Restart to apply?')] and LANG_COPY not in m.files and 'LANG' not in m.config  # Cancel
m.answer=10; m.calls=[]; assert m.call(address=f,args=(ctx,m.event,0,0),gap=0)==0
assert m.files[LANG_COPY]==LANG_CARD['/mnt/mmc/.langs/lang/de.tsv'] and m.config['LANG']=='de' and any(c[0]=='stock_reboot' for c in m.calls)
assert LANG_COPY+'.new' not in m.files; passed()
# The next start, the card gone: stock's texts by key and English, Q2 Pod's by English; a text without a line, or
# whose English changed, stays English.
m=lang_machine({LANG_COPY:LANG_CARD['/mnt/mmc/.langs/lang/de.tsv']},{'LANG':'de'}); m.scope_tree={}
m.handlers[int(manifest['patch_symbols']['stock_locale_tr_trampoline'],16)]='stock_locale_tr'
stock_tr=lambda key: m.text(m.call(address=HOOKS['locale_info_tr'][0],args=(0x1234,m.string(key),0,0),gap=0))
assert [stock_tr(k) for k in ('msg_saved','msg_gone','asset English')]==['Gespeichert','Gone','asset English']
assert m.text(m.call(address=payload_syms['tr'],args=(m.string('Restart to apply?'),0,0,0),gap=0))=='Neu starten?'
other=m.string('Cancel'); assert m.call(address=payload_syms['tr'],args=(other,0,0,0),gap=0)==other  # the same pointer
assert [stock_tr(k) for k in ('system_netservice','system_reset')]==['Network Services','Backup & Reset']
m.stock={'msg_saved':'Saved!'}; assert stock_tr('msg_saved')=='Saved!'  # stock's English changed: its line no longer fits
buttons,rows=lang_page(m); assert rows==[('unselect','English')],rows; passed()  # no card, no row to reach it by
print('Languages: the row with a pack, the page, a pick, Cancel, the copy at the next start passed.')
print('Boot settings: conditional row/order, restart, card removal and failed atomic writes passed.')

from build import AUDIO_EXTENSION_CALLS
for site in AUDIO_EXTENSION_CALLS:
    for ext, accepted in (('.m4b',1),('.M4B',1),('.m4B',1),('.M4b',1),('.m4a',1),('.M4A',1),('.flac',1),('.mp3',1),('.m4b.tmp',0),('.pdf',0)):
        m=Machine(); m.mock('strstr@GLIBC_2.0')
        formats=m.string('.mp3 .flac .m4a .M4A'); suffix=m.string(ext)
        m.word(0x7000f000+(0xdd4 if site==0x5d8c5c else 0xd64),formats)
        def extension_return(u,address,size,unused):
            u.reg_write(UC_MIPS_REG_PC,0x1000000)
        m.u.hook_add(UC_HOOK_CODE,extension_return,begin=site+8,end=site+8)
        assert bool(m.call(address=site,args=(formats,suffix,0,0),gap=0))==bool(accepted)
        passed()


# SyncLink's replies: the row a phone asks for against the list's size, at each of the 25 compares. A row of the list
# goes on, and one before the first is past the end, as one after the last is.
from build import SYNCLINK_ROWS
m=Machine(); wild=Machine(patched=False)
for old,sites in SYNCLINK_ROWS.items():
    for site in sites:
        for row,rows in ((0,3),(2,3),(3,3),(0,0),(0,20000),(-1,3),(-100000,3),(-2**31,3)):
            for machine,inside in ((m,0<=row<rows),(wild,row<rows)):
                u=machine.u
                for reg,value in ((old>>21&31,row),(old>>16&31,rows)): u.reg_write(UC_MIPS_REG_ZERO+reg,value&0xffffffff)
                u.emu_start(site,site+4,count=1); assert u.reg_read(UC_MIPS_REG_V0)==inside,(hex(site),row,rows)
    passed()
