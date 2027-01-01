"""Stock's scan of the card and what it stores, music scope, Search kept, Liked Songs and Playlists' rows."""
from q2emu import *

# Stock Shuffle draws twice. Previous and Next can then walk both steps without a new draw.
m=QueueMachine(mode=2); m.mock('pthread_mutex_lock@GLIBC_2.0','pthread_mutex_unlock@GLIBC_2.0')
m.call(address=syms['mclNextSong'],args=(0,0,0,0),gap=0); m.word(O['MCL_POS'],1)
for key,want in (('Prev',0),('Next',1),('Next',2),('Prev',1),('Prev',0),('Next',1),('Next',2)):
    m.call(address=syms['mcl'+key+'Song'],args=(0,0,0,0),gap=0); assert m.mcl('MCL_POS')==want
assert m.picks==[1,1]
passed()
# Scan Folders' row click (#254): a tap past stock's tick column on a folder with no folders inside moves to x 0, which
# ticks; one holding folders opens as it was, and a tap already in the column, or off any row, is never listed.
for index,x,want,listed in ((0,200,200,['/m/0']),(1,200,0,['/m/1']),(2,81,0,['/m/2']),(1,80,80,[])):
    m=SpecFolderMachine(); assert m.tap(index,x)==(listed,(0x77,want)),(index,x,m.listed,m.seen)
m=SpecFolderMachine(); assert m.tap(1,200,on_row=False)==([],(0x77,200)); passed()
# ... and its ticks last from folder to folder. Stock's are the listed folder's alone, cleared by every folder opened and
# every Return, so albums ticked under two artists never reached one scan and Scan in a folder with none ticked said
# "Folder not specified". Each folder shows its ticks again, with stock's select-all flag when they are all its rows.
m=SpecFolderMachine(); assert m.enter()==1 and m.scan()=='stock'  # nothing ticked: stock's click, its message
assert m.enter(0)==1; m.tick(0); assert m.back()==1 and m.ticks==[0,0] and not m.all()  # A/1 ticked, back at the card
assert m.enter(1)==1 and m.ticks==[0]; m.tick(0); assert m.back()==1 and m.ticks==[0,0]  # B/1 too
assert m.enter(0)==1 and m.ticks==[1,0] and not m.all() and m.back()==1  # A lists its tick again
assert m.enter(1)==1 and m.ticks==[1] and m.all()==1 and m.back()==1  # B's is its every row
assert m.scan()==['/mnt/mmc/A/1','/mnt/mmc/B/1'] and m.enter()==1 and m.scan()=='stock'  # one scan takes both, and forgets them
# A tick taken off again leaves; the listed folder's ticks count without leaving it; a refused folder keeps them.
m=SpecFolderMachine(); m.enter(); m.enter(0); m.tick(0); m.tick(1); m.back(); m.enter(0); m.tick(0); assert m.enter(0)==-1 and m.ticks==[0,1]
m.back(); m.tick(1); assert m.scan()==['/mnt/mmc/A/2','/mnt/mmc/B']
# Cancel unticks every folder, the ones not listed too; Return from the card's list, which leaves the page, forgets them.
m=SpecFolderMachine(); m.enter(); m.enter(0); m.tick(0); m.back(); m.tick(1); m.cancel(); assert m.ticks==[0,0] and m.order==['stock_cancel']
assert m.enter(0)==1 and m.ticks==[0,0] and m.scan()=='stock'
m=SpecFolderMachine(); m.enter(); m.enter(0); m.tick(0); m.back(); assert m.back()==0 and m.enter()==1 and m.enter(0)==1 and m.ticks==[0,0]
# Seventeen ticks outgrow the list's first block of sixteen and all reach the scan.
m=SpecFolderMachine(); m.TREE={'/mnt/mmc':tuple(f'/mnt/mmc/{i}' for i in range(17))}; m.enter(); m.ticks=[1]*17
assert m.scan()==sorted(m.TREE['/mnt/mmc']) and len(m.resized)==1; passed()
# Update Library: the stock scanner, nested folders and all, has no song limit. Only the folder listing, paths and
# database insert are mocked.
SONGS,STOP,LISTING=0xa56164,0xa56168,0xa55d58  # toolsGetMusicNum's count, toolsStopUpdateMusic's flag, the listing deque
class ScanMachine(Machine):
    def __init__(self,tree,songs,patched=True,stop_at=None):
        super().__init__(patched); self.tree=tree; self.added=[]; self.stop_at=stop_at
        for n in ('toolsSetScanFolderPath','toolsCheckItemExist','_create_deque','deque_init','deque_destroy','deque_size','deque_at',
                  'sprintf@GLIBC_2.0'): self.handlers[syms[n]]='scan:'+n
        self.handlers.pop(syms['toolsLoadAllFile'],None)  # stock's own code, as the payload calls it too
        self.handlers[0x5da4d0]='scan:list'; self.handlers[0x5de02c]='scan:insert'  # private: lists a folder, adds a song
        self.root=self.alloc(0x20); self.word(SONGS,songs); self.word(LISTING,self.root)
        self.listings={self.root:[]}; self.listed=[]; self.trace=[]; self.paths={}; self.created=0
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        if not name.startswith('scan:'): return super().hook(u,address,size,unused)
        assert u.reg_read(UC_MIPS_REG_T9)==address
        name=name[5:].split('@')[0]; a,b,c,d=[u.reg_read(r) for r in REGS]; ret=0
        if name=='list':
            path=self.text(a); self.listed.append(path); self.clear(listing:=self.listings[self.get(LISTING)])
            for i,n in enumerate(self.tree[path]):
                r=self.alloc(0x60); self.word(r+O['REC_NAME'],self.string(n)); self.word(r+O['REC_PATH'],self.string(f'{path}/{n}'))
                folder=f'{path}/{n}' in self.tree; self.word(r+O['REC_TYPE'],4 if folder else 8); listing.append(r); self.paths[r]=f'{path}/{n}'
                self.word(r+O['REC_CUE_START'],self.tree[path][:i].count(n))  # a CUE sheet's songs, one name each
        elif name=='_create_deque':
            assert self.text(a)=='stSongInfo'; self.created+=1; ret=self.alloc(0x20); self.listings[ret]=None
        elif name=='deque_init': assert self.listings[a] is None; self.listings[a]=[]
        elif name=='deque_destroy': assert a not in (self.root,self.get(LISTING)); self.clear(self.listings.pop(a))
        elif name=='deque_size': assert a==self.get(LISTING); ret=len(self.listings[a])
        elif name=='deque_at': assert a==self.get(LISTING); ret=self.listings[a][b]
        elif name=='toolsSetScanFolderPath': self.trace.append((name,self.text(a)))
        elif name=='toolsCheckItemExist': self.trace.append((name,*self.record(a),self.text(b),c))
        elif name=='sprintf': assert self.text(b)=='%s/%s'; u.mem_write(a,f'{self.text(c)}/{self.text(d)}'.encode()+b'\0')
        elif name=='insert':
            self.added.append(self.paths[a]); self.trace.append((name,*self.record(a),self.text(b) if b else b)); self.word(SONGS,self.get(SONGS)+1)
            if len(self.added)==self.stop_at: self.byte(STOP,1)  # Back on the Update Library dialog
        self.returns(ret)
    def record(self,r): return *(self.text(self.get(r+O[k])) for k in ('REC_NAME','REC_PATH')),self.get(r+O['REC_CUE_START'])
    def clear(self,listing):  # as libcstl frees a deque's records: a read of one after this is of a freed row
        for r in listing: self.u.mem_write(self.get(r+O['REC_NAME']),b'freed\0'[:len(self.text(self.get(r+O['REC_NAME'])))]); self.u.mem_write(r,b'\xff'*0x58)
        listing.clear()
def scan(songs,tree={'/m':['a']},**kw):
    """(return, songs added, stop flag, count): 1 finished, 0 stopped."""
    m=ScanMachine(tree,songs,**kw)
    return m.call(address=syms['toolsLoadAllFile'],args=(m.string('/m'),0,0,0),gap=0),m.added,m.u.mem_read(STOP,1)[0],m.get(SONGS)
for patched in (True,False):
    for songs in (19999,20000,32767,32768,64999,65000,65001):
        assert scan(songs,patched=patched)==(1,['/m/a'],0,songs+1),(patched,songs); passed()
nested={'/m':['a','sub','b'],'/m/sub':['c','d']}
assert scan(0,nested)==(1,['/m/a','/m/sub/c','/m/sub/d','/m/b'],0,4); passed()
assert scan(64998,nested)==(1,['/m/a','/m/sub/c','/m/sub/d','/m/b'],0,65002); passed()  # past 65,000 inside a subfolder
assert scan(0,nested,stop_at=2)==(0,['/m/a','/m/sub/c'],1,2); passed()  # stock's look at the stop flag before each entry
assert scan(0,{'/m':['a','b','c']},stop_at=1)==(0,['/m/a'],1,1); passed()
# Each folder is listed once: a subfolder into a deque of its own (scan_subfolder.c), where stock lists its parent again
# after it. The records, their order, the calls around them and the stop flag's effect are stock's, at every depth,
# with or without the folder scan's existing-song check.
from build import SCAN_SUBFOLDER, SCAN_RELIST
for site,old,new in ((*SCAN_SUBFOLDER,jal(payload_syms['ringnav_scan_subfolder'])),(*SCAN_RELIST,0)):
    assert (struct.unpack_from('<I',(B/'stock-demo').read_bytes(),fileoff(demo,site))[0],struct.unpack_from('<I',demo,fileoff(demo,site))[0])==(old,new)
deep={'/m':['first',"it's",'song.flac','empty','a.ape','a.ape','a.ape','last'],  # folders first and last, a CUE sheet's songs
      '/m/first':["Don't.flac",'one'],'/m/first/one':['1.flac','two','2.flac'],'/m/first/one/two':['three','x.flac','none','y.flac'],
      '/m/first/one/two/three':['z.flac'],'/m/first/one/two/none':[],"/m/it's":["who's"],"/m/it's/who's":["a'b.flac"],
      '/m/empty':[],'/m/last':['l','l2'],'/m/last/l':['in.flac'],'/m/last/l2':['only']}
def walked(check,patched,tree=deep,stop_at=None):
    m=ScanMachine(tree,0,patched,stop_at); m.budget=2_000_000
    ret=m.call(address=syms['toolsLoadAllFile'],args=(m.string('/m'),m.string('songtable'),check,0),gap=0)
    assert m.get(LISTING)==m.root and list(m.listings)==[m.root]  # the deque put back and no other left, stopped or not
    return (ret,m.trace,m.u.mem_read(STOP,1)[0],m.get(SONGS)),m
folders=[f'{p}/{n}' for p in deep for n in deep[p] if f'{p}/{n}' in deep]
for check in (0,1):
    want,m=walked(check,False); assert len(m.added)==13 and len(m.listed)==1+2*len(folders)
    # Stock waits once per entry, and once more on returning from each subfolder.
    waits=sorted(c[1] for c in m.calls if c[0].startswith('usleep'))
    assert waits==[1]*(len(m.added)+len(folders))+[2]*len(folders)
    got,m=walked(check,True); assert got==want and sorted(m.listed)==sorted(deep) and m.created==len(folders)
    assert not any(c[0].startswith('usleep') for c in m.calls)
    for stop_at in range(1,14):
        want,_=walked(check,False,stop_at=stop_at); got,m=walked(check,True,stop_at=stop_at)
        assert got==want and got[0]==0 and len(m.listed)==len(set(m.listed)); passed()
# A root with its slash, and an empty card, which answers stock's -1.
m=ScanMachine({'/m/':['s','a'],'/m//s':['b']},0)
assert m.call(address=syms['toolsLoadAllFile'],args=(m.string('/m/'),0,0,0),gap=0)==1 and m.added==['/m//s/b','/m//a']
assert m.listed==['/m/','/m//s']; passed()
assert walked(0,True,{'/m':[]})[0]==walked(0,False,{'/m':[]})[0]==(-1,[('toolsSetScanFolderPath','/m')],0,0); passed()
# A folder rescan refreshes existing tags in place, including quoted paths/tags and CUE rows.
# Run the actual recursive scanner and refresh wrapper against SQLite; full scans still add songs.
from build import SCAN_REFRESH
assert struct.unpack_from('<I',demo,fileoff(demo,SCAN_REFRESH[0]))[0]==jal(payload_syms['ringnav_scan_refresh'])
class FolderTagsMachine(ScanMachine):
    def __init__(self,patched=True,cue=False,valid=True,songs=1,title="New artist's tags"):
        super().__init__({'/m':["it's.flac"]},songs,patched=patched)
        self.valid=valid; self.cue=cue; self.title=title; self.reads=0; self.updates=[]
        self.db=sqlite3.connect(':memory:')
        self.db.execute('create table songtable(id primary key,filename,fileurl,album,songer,style,name,composer,albumsonger,year,track,cd_num,time,time_end,time_create,Initial)')
        self.old=(7,"it's.flac","/m/it's.flac",'Old album','Old artist','Old genre','Old title','Old composer','Old album artist',1990,1,1,10 if cue else 0,20 if cue else 0,123,ord('O'))
        self.db.execute('insert into songtable values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',self.old)
        # Another CUE segment in the same file must keep its own tags.
        self.db.execute('insert into songtable values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(8,*self.old[1:12],30,40,456,ord('O')))
        for n in ('taglib_file_new','taglib_file_tag','taglib_file_free','toolsGetMusicInfo','sqlite3_exec','toolsTrimLeft','toolsTrimRight','toolsHanziToPinyin'):
            self.handlers[syms[n]]='refresh:'+n
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        a,b,c,d=[u.reg_read(r) for r in REGS]
        if name=='scan:toolsCheckItemExist':
            # The real folder listing includes the path and any parsed CUE tags.
            self.word(a+O['REC_PATH'],self.string("/m/it's.flac"))
            if self.cue:
                for off,v in ((0x48,10),(0x4c,20),(0x30,2026),(0x3c,3),(0x40,2)): self.word(a+off,v)
                for off in (0x14,0x18,0x1c,0x10,0x20,0x24): self.word(a+off,self.string("CUE's tags"))
            ret=self.text(self.get(a+O['REC_NAME']))!="new.flac"
        elif name.startswith('refresh:'):
            name=name[8:]; ret=0
            if name=='taglib_file_new':
                assert b==0  # TagLib's vendor ABI: tags only, no audio-properties scan.
                ret=123 if self.valid else 0
            elif name=='taglib_file_tag': assert a==123; ret=456
            elif name in ('toolsTrimLeft','toolsTrimRight'): u.mem_write(a,self.text(a).strip().encode()+b'\0')
            elif name=='toolsHanziToPinyin': u.mem_write(b,self.text(a).encode()+b'\0')
            elif name=='toolsGetMusicInfo':
                self.reads+=1; assert (a,self.text(c))==(0,"/m/it's.flac"); ret=1
                for off in (0,0x100,0x200,0x280,0x480,0x580): u.mem_write(b+off,(self.title if off==0x280 else "New artist's tags").encode()+b'\0')
                for off,v in ((0x680,2026),(0x684,2),(0x688,3)): self.word(b+off,v)  # year, disc, track
            elif name=='sqlite3_exec':  # on stock's own connection, in the batch scanSpecFolder commits at its end
                assert a==self.get(O['SHARED_DB']); sql=self.text(b); self.updates.append(sql)
                if sql!='BEGIN;': self.db.execute(sql)
        else: return super().hook(u,address,size,unused)
        self.returns(ret)
    def rescan(self):
        return self.call(address=syms['toolsLoadAllFile'],args=(self.string('/m'),self.string('songtable'),1,0),gap=0)
for patched in (False,True):
    for cue in (False,True):
        for valid in (False,True):
            m=FolderTagsMachine(patched,cue,valid); assert m.rescan()==1 and not m.added and m.get(SONGS)==1
            row=m.db.execute('select * from songtable where id=7').fetchone()
            changed=patched and (cue or valid)
            assert row==((7,*m.old[1:3],*(["CUE's tags" if cue else "New artist's tags"]*6),2026,3,2,*m.old[12:15],ord('C' if cue else 'N')) if changed else m.old)
            assert m.db.execute('select * from songtable where id=8').fetchone()==(8,*m.old[1:12],30,40,456,ord('O'))
            assert [q[:6] for q in m.updates]==['BEGIN;','update']*changed and m.get(O['SCAN_PENDING'])==changed and m.reads==(patched and not cue and valid); passed()
for title,letter in (("  lower title  ",'L'),('7 songs','*'),('!song','#'),('','I'),('(null)','I')):
    m=FolderTagsMachine(title=title); assert m.rescan()==1
    assert m.db.execute('select Initial from songtable where id=7').fetchone()==(ord(letter),); passed()
m=FolderTagsMachine(songs=65000)  # a folder scan adds a new file at any count, and refreshes the old one beside it
m.tree['/m']=['new.flac',"it's.flac"]
assert m.rescan()==1 and m.added==['/m/new.flac'] and m.get(SONGS)==65001 and not m.u.mem_read(STOP,1)[0]
assert m.db.execute('select albumsonger from songtable where id=7').fetchone()==("New artist's tags",)
passed()
# Update Library's quick scan (library_scan.c) through stock's own toolsLoadAllFile and insert (0x5de02c): only the
# folder listing, the tag read and SQLite's C API are ours, the last over a real database. The first scan is full; the
# next one sends the insert new songs only, updates a changed one by its id, and takes away a deleted one; a CUE sheet
# read the same costs no SQL, and an edited one updates its track from the sheet.
class QuickScanMachine(FileMocks,ScanMachine):
    def __init__(self,tree):
        super().__init__(tree,0); self.file_mocks('qs:'); self.handlers.pop(0x5de02c); self.info={}; self.sqls=[]
        self.db=sqlite3.connect(':memory:',isolation_level=None); self.cues={}; self.reads=[]; self.looked=0
        for n in ('toolsInitDatabase','toolsClearDbCount','toolsDatabaseCommit','toolsGetFreeSpace','toolsCheckItemExist','toolsGetMusicInfo',
                  'toolsTrimLeft','toolsTrimRight','toolsHanziToPinyin','utf8_to_pinyin','sqlite3_exec','sqlite3_free','taglib_file_new','taglib_file_tag',
                  'taglib_file_free','strcpy@GLIBC_2.0','strncmp@GLIBC_2.0','strstr@GLIBC_2.0','qsort@GLIBC_2.0','open@GLIBC_2.0','read@GLIBC_2.0',
                  'close@GLIBC_2.0','unlink@GLIBC_2.0','fflush@GLIBC_2.0','fsync@GLIBC_2.0','ferror@GLIBC_2.0','fileno@GLIBC_2.0',
                  '__ctype_toupper_loc@GLIBC_2.3'):
            self.handlers[syms[n]]='qs:'+n
        self.handlers.pop(syms['toolsGetUserStop'],None); self.handlers[syms['strcmp@GLIBC_2.0']]='tk_strcmp'
        def syscall(u,intno,unused):
            assert u.reg_read(UC_MIPS_REG_V0)==4366; fd=signed(u.reg_read(REGS[0])); path=self.text(u.reg_read(REGS[1]))
            at=self.stat(path if fd==-100 else f'/mnt/mmc/{path}'); buf=self.get(u.reg_read(UC_MIPS_REG_SP)+16); u.mem_write(buf,bytes(256))
            if at is not None: self.word(buf+28,0o100644); self.word(buf+40,at[0]); self.word(buf+112,at[1])
            u.reg_write(UC_MIPS_REG_A3,at is None); u.reg_write(UC_MIPS_REG_V0,2 if at is None else 0)  # ENOENT, as the kernel returns it
        self.u.hook_add(UC_HOOK_INTR,syscall)
    def stat(self,path):
        folder,name=path.rsplit('/',1)
        return self.info.get(path,(1,1)) if name in self.tree.get(folder,()) else None
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        a,b,c,d=[u.reg_read(r) for r in REGS]; ret=0
        if name=='scan:list':
            path=self.text(a); self.clear(listing:=self.listings[self.get(LISTING)])
            for n in self.tree[path]:
                for cue in self.cues.get(f'{path}/{n}',(None,)):
                    r=self.alloc(0x60); self.word(r+O['REC_NAME'],self.string(cue[2] if cue else n)); self.word(r+O['REC_PATH'],self.string(f'{path}/{n}'))
                    self.word(r+O['REC_TYPE'],4 if f'{path}/{n}' in self.tree else 8); self.word(r+O['REC_CREATED'],777); listing.append(r)
                    if cue:
                        for at,v in zip((O['REC_CUE_START'],O['REC_CUE_END']),cue): self.word(r+at,v)
                        for at,v in zip((O['REC_TRACK'],O['REC_DISC']),cue[3:]): self.word(r+at,v)
                        for at in (O['REC_ALBUM'],O['REC_ARTIST'],O['REC_TITLE']): self.word(r+at,self.string(cue[2]))
            return self.returns(0)
        if not name.startswith('qs:'): return super().hook(u,address,size,unused)
        name=name[3:].split('@')[0]
        if name=='toolsInitDatabase':
            self.word(O['SHARED_DB'],123); ret=1
            if c: self.db.execute('drop table if exists songtable'); self.sqls.append('drop')
            self.db.execute('create table if not exists songtable(id INTEGER PRIMARY KEY AUTOINCREMENT,filename,fileurl,album,songer,style,name,composer,'
                            'albumsonger,year,track,cd_num,time,time_end,time_create,Initial,bitdepth,samprate)')
        elif name=='toolsClearDbCount': self.word(O['SCAN_PENDING'],0); self.word(SONGS,0); self.byte(STOP,0)
        elif name=='toolsDatabaseCommit': assert not self.get(O['SCAN_PENDING']) and not self.db.in_transaction
        elif name=='toolsGetFreeSpace': ret=1
        elif name=='toolsCheckItemExist': self.looked+=1
        elif name=='toolsGetMusicInfo':
            path=self.text(c); self.reads.append((a,path)); u.mem_write(b,bytes(0x694)); u.mem_write(b+0x280,f'1 {self.stat(path)[1]}'.encode()); self.word(b+0x690,96000); ret=1
        elif name in ('toolsHanziToPinyin','utf8_to_pinyin'): u.mem_write(b,self.text(a).encode()+b'\0')
        elif name=='toolsTrimLeft' or name=='toolsTrimRight': u.mem_write(a,self.text(a).strip().encode()+b'\0')
        elif name in ('taglib_file_new','taglib_file_tag'): ret=456
        elif name=='strcpy': u.mem_write(a,self.raw(b)+b'\0'); ret=a
        elif name=='strncmp': x,y=self.raw(a)[:c],self.raw(b)[:c]; ret=(x>y)-(x<y)
        elif name=='strstr': at=self.text(a).find(self.text(b)); ret=a+at if at>=0 else 0
        elif name=='qsort': self.qsort(a,b,c,d)
        elif name=='open': ret=9
        elif name=='read': ret=4096
        elif name=='__ctype_toupper_loc': table=self.alloc(1024); ret=self.alloc(4); self.word(ret,table); u.mem_write(table,struct.pack('<256I',*[ord(chr(i).upper()) if i<128 else i for i in range(256)]))
        elif name=='unlink': self.files.pop(self.text(a),None)
        elif name=='sqlite3_exec':
            sql=self.text(b); self.sqls.append(sql); assert a==123
            try:
                for row in self.db.execute(sql).fetchall():
                    values=self.alloc(4*len(row))
                    for i,x in enumerate(row): self.word(values+4*i,self.string(str(x)))
                    if self.nested(c,d,len(row),values,0): ret=4; break
            except sqlite3.OperationalError: ret=1
        elif name in self.FILE_NAMES: ret=self.file_op(u,name,a,b,c,d)
        self.returns(ret)
    FILE_NAMES=[n.split('@')[0] for n in FileMocks.FILE_FNS]
    def update(self):
        self.reads=[]; self.sqls=[]; self.count=60_000_000
        assert self.call(address=payload_syms['library_update'],args=(self.string('/mnt/mmc'),1,0,0),gap=0)==1
        assert not self.looked and self.get(SONGS)==self.rows('count(*)')[0]
        self.db.execute('create index if not exists songtable_album on songtable(album collate nocase)')  # library_scan's
        return [s.split(' ',1)[0] for s in self.sqls if s[:6] in ('insert','update','delete')]
    def rows(self,what): return [r[0] for r in self.db.execute(f'select {what} from songtable order by id')]
m=QuickScanMachine({'/mnt/mmc':["it's.flac",'sub','z.mp3'],'/mnt/mmc/sub':['image.flac','b.mp3']})
m.cues['/mnt/mmc/sub/image.flac']=[(0,10,'One'),(10,0,'Two')]
assert m.update()==['insert']*5 and m.sqls[0]=='drop' and m.rows('time_create')==[777]*5; passed()
assert m.rows('fileurl')==["/mnt/mmc/it's.flac",'/mnt/mmc/sub/image.flac','/mnt/mmc/sub/image.flac','/mnt/mmc/sub/b.mp3','/mnt/mmc/z.mp3']
assert m.update()==[] and not m.reads and m.rows('id')==[1,2,3,4,5]; passed()
assert not any(c[0].startswith('usleep') for c in m.calls)
m.tree['/mnt/mmc'].append('new.mp3'); m.tree['/mnt/mmc/sub'].remove('b.mp3'); m.info["/mnt/mmc/it's.flac"]=(1,2)
m.cues['/mnt/mmc/sub/image.flac']=[(0,10,'One'),(10,0,"Two's")]
assert m.update()==['update','update','insert','delete'] and [p for a,p in m.reads]==["/mnt/mmc/it's.flac",'/mnt/mmc/new.mp3']
assert m.rows('id')==[1,2,3,5,6] and m.rows('name')==['1 2','One',"Two's",'1 1','1 1'] and m.rows('samprate')[0]==96000
assert m.rows('filename')==["it's.flac",'One',"Two's",'z.mp3','new.mp3']; passed()
assert m.update()==[] and not m.reads; passed()
# A track number alone, a disc number alone and back to an unnumbered track.
for track,disc in ((3,0),(0,0),(0,2),(0,0)):
    m.cues['/mnt/mmc/sub/image.flac'][0]=(0,10,'One',track,disc)
    assert m.update()==['update'] and not m.reads
    assert m.db.execute('select track,cd_num from songtable where id=2').fetchone()==(track,disc)
    assert m.update()==[] and not m.reads
passed()
# Saved Favourites and playlist entries stay stored, in order, including spoken-only lists.
paths=['/mnt/mmc/pOdCaStS/Show/episode.mp3','/mnt/mmc/Music/song.flac',
       '/mnt/mmc/AUDIOBOOKS/chapter.mp3','/mnt/mmc/elsewhere/BOOK.M4B',
       '/mnt/mmc/Podcasts Extra/song.mp3','/mnt/mmc/Music/Podcasts/song.mp3']
for cls in (0xf00a,0xff20):
    for selected in (paths,[paths[0],paths[2],paths[3]]):
        m=SongsMachine(rows=len(selected))
        for i,path in enumerate(selected):
            m.word(m.row(i)+O['REC_PATH'],m.string(path))
            m.word(m.row(i)+O['REC_TITLE'],m.string('Tagged'))
        stored=m.deque(m.items(m.get(syms['p_deque_showlist'])))
        m.found=m.items(stored)
        before=[bytes(m.u.mem_read(r,0x60)) for r in m.items(stored)]
        n=m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
        want=[f'Row {i}' for i,path in enumerate(selected) if cls==0xf00a or path in paths[1:2]+paths[4:]]
        assert m.names(m.get(syms['p_deque_showlist']))==want and n==len(want)
        assert [bytes(m.u.mem_read(r,0x60)) for r in m.items(stored)]==before
# Discovery stays playable in explicit playlists but is hidden from stored library views.
discovery_paths=['/mnt/mmc/Discovery/weekly/song.flac', '/mnt/mmc/dIsCoVeRy/track.flac',
                 '/mnt/mmc/Discovery Extra/song.flac', '/mnt/mmc/Music/Discovery/song.flac',
                 '/mnt/mmc/Discovery.flac', '/mnt/mmc/Music/keeper.flac']
for cls in (0xf00a,0xf008,0xf007,0xff20):
    for selected in (discovery_paths,discovery_paths[:2]):
        m=SongsMachine(rows=len(selected))
        m.scope_tree={'/mnt/mmc':[('Discovery',4)],'/mnt/mmc/Discovery':[]}
        m.scope_markers={'/mnt/mmc/Discovery/database.ignore'}; m.scope_scan()
        for i,path in enumerate(selected):
            m.word(m.row(i)+O['REC_PATH'],m.string(path))
            m.word(m.row(i)+O['REC_TITLE'],m.string('Tagged'))
        stored=m.deque(m.items(m.get(syms['p_deque_showlist'])))
        m.found=m.items(stored)
        before=[bytes(m.u.mem_read(r,0x60)) for r in m.items(stored)]
        n=m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
        want=[f'Row {i}' for i in range(len(selected)) if cls==0xff20 or i>=2]
        assert n==len(want) and m.names(m.get(syms['p_deque_showlist']))==want
        assert [bytes(m.u.mem_read(r,0x60)) for r in m.items(stored)]==before
        assert m.get(payload_syms['library_music'])==0
passed()
# A playlist container remains even when its name/path looks like spoken audio.
m=ClassMachine(rows=1); m.word(m.row(0)+O['REC_TYPE'],4)
m.word(m.row(0)+O['REC_PATH'],m.string(paths[0]))
assert m.call(address=HOOKS['load_localclass_list'][0],args=(0xf00b,0,0,0),gap=0)==1
passed()
# Playlists' rows go to p_deque_playlist, so stock's count can outrun the showlist (empty after boot):
# the untitled-row pass reads the showlist's own rows only (also library_poll's import, which loads it).
for rows in (0,2):
    m=PlaylistsMachine(rows=rows)
    if rows: m.word(m.row(0)+O['REC_NAME'],m.string('a.flac')); m.word(m.row(0)+O['REC_PATH'],m.string('/p/a.flac'))
    assert m.call(address=HOOKS['load_localclass_list'][0],args=(0xf00b,0,0,0),gap=0)==18
    if rows: assert m.text(m.get(m.row(0)+O['REC_TITLE']))=='a'
passed()
# iPod song rows: an untagged song's title is its file name without the extension; a tag stays.
m=SongsMachine(page='localclass_page',cls=0xf001,rows=2); m.found=[m.song('a.flac'),m.song('Row 1')]
m.word(m.found[1]+O['REC_TITLE'],m.string('Tagged')); m.word(m.found[0]+O['REC_PATH'],m.string('/p/a.flac'))
m.call(address=HOOKS['load_localclass_list'][0],args=(0xf001,0,0,0),gap=0)
assert [m.text(m.get(m.row(i)+O['REC_TITLE'])) for i in (0,1)]==['a','Tagged']; passed()
# My Fav, Frequent and Recent: a row stock copied without its title takes the library's, by path, not
# its file name. Only the untitled rows' songs are read from the library, not the library.
for cls in (0xf00a,0xf008,0xf007):
    m=SongsMachine(page='localclass_page',cls=0xf001,rows=2)
    m.found=m.items(m.get(syms['p_deque_showlist']))
    m.word(m.row(0)+O['REC_NAME'],m.string('05-song.flac')); m.word(m.row(0)+O['REC_PATH'],m.string('/p/05-song.flac'))
    m.handlers.pop(syms['getAllMusic']); m.split=[m.song('Row 0'),m.song('05-song.flac'),m.song('other')]; m.word(m.split[1]+O['REC_TITLE'],m.string('Song'))
    m.word(m.split[0]+O['REC_PATH'],m.string('/p/05-song.flac')); m.word(m.split[0]+O['REC_CUE_START'],1)  # a CUE image's other track
    m.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
    t=m.get(m.row(1)+O['REC_TITLE'])  # no library title: as before
    assert m.text(m.get(m.row(0)+O['REC_TITLE']))=='Song' and m.text(t)=='Row 1', hex(cls)
    assert m.fetched==2, m.fetched  # the two of /p/05-song.flac; Row 1's path has none
passed()
# An empty category list says so once its page is up, instead of a black page.
m=ClassMachine(page='localclass_page',cls=0xf001,rows=0)
assert m.call(address=HOOKS['load_localclass_list'][0],args=(0xf006,0,0,0),gap=0)==0 and not m.toasts
m.advance(0); assert [t[3] for t in m.toasts]==['Update Library first']; passed()
# Albums: each stock row (a name) becomes that name's albums, told apart by album artist, else folder.
m=ClassMachine(page='localclass_page',cls=0xf001,rows=2); m.word(m.row(1)+O['REC_ALBUM'],m.string('Other'))
m.split=[m.song('Baroness'),m.song('STP')]; m.word(m.split[1]+O['REC_PATH'],m.string('/q/STP'))
assert m.call(address=HOOKS['load_localclass_list'][0],args=(0xf003,0,0,0),gap=0)==3
assert m.names(m.get(syms['p_deque_showlist']))==['Baroness','STP','Row 1']; passed()
# ...and comes back unread (library_lists.c albums_again): a load with the list still on show, and the Return from an
# album's songs (0xff10), which take a deque of their own while the Albums one waits for its page, run no query and
# copy no row, and the page's title is set again; the songs' deque goes. A library write reads it again, and the page
# closing (its EVT_DESTROY, handled once a page) frees a list waiting aside. Machines of its own: m stays the split's.
def albums_kept():
    def load(q,cls=0xf003): return q.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
    def read(q): return [c[0] for c in q.calls if c[0] in ('getAllAlbum','stock_localclass','deque_init_copy','deque_assign','_deque_push_back')]
    def split_machine():
        q=ClassMachine(page='localclass_page',cls=0xf001,rows=2); q.word(q.row(1)+O['REC_ALBUM'],q.string('Other'))
        q.split=[q.song('Baroness'),q.song('STP')]; q.word(q.split[1]+O['REC_PATH'],q.string('/q/STP')); return q
    q=split_machine(); assert load(q)==3
    page=q.node('window','album_page'); q.nodes[q.wm]={'children':[page]}
    shown=q.get(syms['p_deque_showlist']); rows=list(q.items(shown)); q.fetched=0
    assert load(q)==3 and q.get(syms['p_deque_showlist'])==shown and q.items(shown)==rows and q.fetched==0
    assert not read(q) and [c[1] for c in q.calls if c[0]=='music_nagvation_title']==[0xf003]
    assert load(q,0xff10)==0  # stock's load: no songs here
    aside=q.get(syms['p_deque_showlist']); assert aside!=shown and q.items(shown)==rows  # the Albums list, whole, waits
    assert load(q)==3 and q.get(syms['p_deque_showlist'])==shown and q.items(shown)==rows and q.fetched==0
    assert not read(q) and aside not in q.deqs
    q.word(payload_syms['library_gen'],q.get(payload_syms['library_gen'])+2)  # a scan or a delete
    load(q); assert 'getAllAlbum' in read(q) and q.fetched==2  # stock's query and ALBUM_SQL's again
    assert load(q,0xff10)==0 and q.get(syms['p_deque_showlist'])!=shown and shown in q.deqs  # aside again, same page
    gone=[h for h in q.nodes[page]['handlers'] if h[0]==O['EVT_DESTROY']]; assert len(gone)==1
    q.nested(gone[0][1],gone[0][2],q.event); assert shown not in q.deqs; passed()  # the page closed: nothing wants it
    # With no Albums page open (Now Playing's Go to Album), an album's songs free the list as stock's load does.
    q=split_machine(); shown=q.get(syms['p_deque_showlist']); load(q); load(q,0xff10)  # its window manager holds none
    assert q.get(syms['p_deque_showlist'])==shown and not [c for c in q.calls if c[0]=='widget_on']; passed()
    # A scan rereads the card's folder markers before its writer moves library_gen: while stock's scan thread runs,
    # the generation still the kept list's, an album's songs set nothing aside and an Albums load reads again.
    q=split_machine(); assert load(q)==3; page=q.node('window','album_page'); q.nodes[q.wm]={'children':[page]}
    shown=q.get(syms['p_deque_showlist']); q.word(O['SCAN_THREAD'],1); q.word(O['SCAN_DONE'],0)
    load(q,0xff10); assert q.get(syms['p_deque_showlist'])==shown  # nothing set aside: the songs had the shared deque
    load(q); assert 'getAllAlbum' in read(q); passed()
    # library_query counts the reads a list must not be kept over: a query that failed.
    class FailingQueryMachine(LibraryQueryMachine):
        answer=None
        def hook(self,u,address,size,unused):
            if address in self.tramps and self.answer is not None: return self.returns(self.answer)
            return super().hook(u,address,size,unused)
    lq=FailingQueryMachine(); lq.word(payload_syms['library_music'],1)
    sql=lq.string('select id,album,songer,fileurl from songtable group by album COLLATE NOCASE')
    def ask(): return lq.call(address=HOOKS['toolsQueryDbTable'][0],args=(lq.string('/mnt/data/database.db'),sql,123,1),gap=0)
    def failed(): return lq.get(payload_syms['library_failed'])
    k=failed(); ask(); assert failed()==k  # answered
    lq.answer=-1; ask(); assert failed()==k+1; passed()  # failed
    # What a kept return costs the payload: its rows checked, a hash of each row's bytes (stock's deque_at, the mock's
    # here, adds its own a row on the Q2), and no query or copy.
    q=ClassMachine(page='localclass_page',cls=0xf001,rows=500); q.budget=5_000_000; assert load(q)==500
    count=[0]; counter=q.u.hook_add(UC_HOOK_CODE,lambda *a: count.__setitem__(0,count[0]+1))
    assert load(q)==500 and not read(q); q.u.hook_del(counter)
    cost_line('albums return 500 kept',count[0]); passed()
albums_kept()
# Search's rows stay while a new query would list the same records (library_lists.c search_kept). Stock's foreground
# handler (0x49faa4), through the build's hook, with stock's builders and search_load_results running for real over the
# machine's deques and widgets: a row's widgets a record. The five queries stage `found` and are counted; stock's two
# steps after a build (0x49c838 the playing row's mark, 0x49df14 the refresh timer) and its cover list's setup
# (albumcoverinfo_init) are the machine's, counted too.
class SearchRowsMachine(QueueMachine):
    budget=400000
    def __init__(self):
        super().__init__(); n={}
        def add(kind,name,*kids): n[name]=self.node(kind,name,list(kids)); return n[name]
        views=[add('view','view_'+t,self.node('list_view','list_view',[add('scroll_view','scroll_view_'+t)]),add('label',f'label_{t}_msg'))
               for t in ('track','artist','album','genre')]
        self.win=self.node('dialog','search_dialog',[add('list_item','list_item_search',add('edit','search_edit')),
                                                     add('tab_control','tab_control',add('pages','pages',*views))])
        parents(self,self.win); self.word(self.win+O['W_PARENT'],self.wm); self.top=self.win
        self.nodes[self.wm]=dict(type='window_manager',name='',children=[self.win],visible=1); self.views=n
        for name in ('SearchMusicByName','SearchSongerByName','SearchAlbumSongerByName','SearchAlbumByName','SearchGenreByName'):
            self.handlers[syms[name]]='S:'+name
        self.handlers[syms['view_create']]='view_create'  # a row's text box: a node, as its other widgets
        self.handlers[syms['get_albumcover_listsize']]='S:covers'  # the cover list's rows: the list it was set up for
        self.mock('widget_use_style','widget_set_name','widget_set_text_utf8','widget_set_visible','widget_set_enable','image_set_draw_type',
                  'image_base_set_image','set_hscroll_label_attribute','tk_snprintf','file_is_playing','getFormatString',
                  'local_songercover_task','local_albumsmallcover_task','albumcoverinfo_init','widget_set_children_layout',
                  'widget_set_focusable','widget_get_prop_int')
        self.list=self.deque([]); self.word(syms['p_deque_searchshowlist'],self.list)
        self.deqs[self.get(syms['tools_pdeq_directory'])][1]=[]
        self.found=[self.song(t) for t in ('Night One','Night Two','Night Three')]; self.tab(0); self.type('')
    def hook(self,u,address,size,unused):
        name=self.handlers.get(address,'')
        if not name.startswith('S:'): return super().hook(u,address,size,unused)
        if name=='S:covers': self.returns(len(self.items(self.list))); return
        self.calls.append((name,self.text(u.reg_read(REGS[0])),0,0))
        self.deqs[self.get(syms['tools_pdeq_directory'])][1]=[self.copy('stSongInfo',e) for e in self.found]
        self.returns(len(self.found))
    def tab(self,i): self.word(0xa40724,i)  # the tab on show: 0 Songs, 1 Artists, 2 Albums, else Genres
    def type(self,text): self.u.mem_write(syms['g_historical_record'],text.encode()+b'\0')  # the text the last confirm took
    def foreground(self):
        """The dialog back on top; what ran: the queries, stock's mark step, its timer step; and, kept apart, the cover
        list's setups and the covers asked for (cover)."""
        assert self.call(address=HOOKS['search_dialog_on_foreground'][0],args=(self.win,self.event,0,0),gap=0,count=3_000_000)==0
        ran=[c[0] for c in self.calls]
        self.cover=ran.count('albumcoverinfo_init'),[c[1:3] for c in self.calls if c[0] in ('local_songercover_task','local_albumsmallcover_task')]
        return [c for c in ran if c.startswith('S:')],ran.count('search_track_highlight_playing'),ran.count('search_timer_start')
    def rows(self,t='track'): return list(self.nodes[self.views['scroll_view_'+t]]['children'])
def search_kept():
    q=SearchRowsMachine(); gen=payload_syms['library_gen']
    # no text: nothing is asked for, where stock's handler lists every song
    assert q.foreground()==([],0,1) and not q.rows() and not q.items(q.list)
    # a text: stock's builder runs, a row a record; again with nothing changed the rows stay, marked, the timer step runs,
    # and the cover list is set up for the search list as the builder sets it, the first rows' covers asked for
    q.type('night'); assert q.foreground()==(['S:SearchMusicByName'],1,1) and q.cover==(1,[(0,9)])
    rows=q.rows(); assert len(rows)==3==len(q.items(q.list))
    assert q.foreground()==([],1,1) and q.rows()==rows and q.cover==(1,[(0,9)])
    # each thing the list depends on, changed, builds the tab again: songtable, the text, another list, a row gone
    q.word(gen,q.get(gen)+2); assert q.foreground()==(['S:SearchMusicByName'],1,1) and q.rows()!=rows and q.foreground()[0]==[]
    q.type('nigh'); assert q.foreground()[0]==['S:SearchMusicByName'] and q.foreground()[0]==[]
    q.deqs[q.list][1]=list(reversed(q.items(q.list))); assert q.foreground()[0]==['S:SearchMusicByName'] and q.foreground()[0]==[]
    q.nodes[q.views['scroll_view_track']]['children'].pop(); assert q.foreground()[0]==['S:SearchMusicByName'] and len(q.rows())==3
    # no text over rows that are still their query's: they stay, marked; over rows that are not, they go with their list
    q.type(''); rows=q.rows(); assert q.foreground()==([],1,1) and q.rows()==rows and len(q.items(q.list))==3
    q.type('nigh'); assert q.foreground()[0]==['S:SearchMusicByName']  # a text back without a query: kept rows were no text's
    q.type(''); assert q.foreground()==([],1,1)
    q.word(gen,q.get(gen)+2); assert q.foreground()==([],0,1) and not q.rows() and not q.items(q.list) and q.cover==(1,[])
    # Artists, by its source: no playing mark and no cover list there, as in stock
    q.type('nigh'); q.tab(1); q.word(syms['artist_type'],1)
    assert q.foreground()==(['S:SearchAlbumSongerByName'],0,1) and q.foreground()==([],0,1) and q.cover==(0,[])
    q.word(syms['artist_type'],0); assert q.foreground()==(['S:SearchSongerByName'],0,1)
    # a scan running: built each time, as stock; done, built once more (its query ran during the scan) and then kept
    q.word(O['SCAN_THREAD'],1); q.word(O['SCAN_DONE'],0)
    assert q.foreground()[0]==['S:SearchSongerByName'] and q.foreground()[0]==['S:SearchSongerByName']
    q.word(O['SCAN_DONE'],1); assert q.foreground()[0]==['S:SearchSongerByName'] and q.foreground()[0]==[]
    # inside stock's confirm the build and the mark are the confirm's own: the handler starts the timer and no more
    q.byte(payload_syms['search_confirming'],1); q.word(gen,q.get(gen)+2); assert q.foreground()==([],0,1) and q.cover==(0,[])
    q.byte(payload_syms['search_confirming'],0); assert q.foreground()[0]==['S:SearchSongerByName']; passed()
search_kept()
# Run the actual Library query wrapper against SQLite, with mixed music/book/podcast tags and Unknowns.
# The flag is scoped by ringnav_localclass above; outside it (Coverflow, folders, Podcasts) SQL stays intact.
lm=LibraryQueryMachine(); AA="ifnull(nullif(albumsonger,''),songer)"
for query in ('select id,songer from songtable group by songer COLLATE NOCASE',
              'select id,albumsonger from songtable group by albumsonger COLLATE NOCASE',
              'select id,album,songer,fileurl from songtable group by album COLLATE NOCASE',
              "select id,album,songer,fileurl,albumsonger from songtable group by album COLLATE NOCASE,ifnull(albumsonger,'') COLLATE NOCASE,case ifnull(albumsonger,'') when '' then rtrim(fileurl,replace(fileurl,'/','')) end",
              "select * from songtable where ifnull(songer,'')='' order by id"):
    for scoped in (0,1,0):
        lm.word(payload_syms['library_music'],scoped)
        lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(query),123,1),gap=0)
        assert (lm.sql==(query.replace('albumsonger',AA) if 'by albumsonger' in query else query)) == (not scoped)
        assert {r[0] for r in lm.results} == ({2} if scoped and 'group by' in query else set() if scoped else
                                             {1,3,4,5,6} if 'group by' in query else {6}),lm.results
# The stock Songs title sorter uses the separate AndSort helper.
lm.word(payload_syms['library_music'],1)
lm.call(address=syms['sort_first_alphabet'],args=(0,0,0,0),gap=0)
assert [r[0] for r in lm.results]==[2] and 'where '+ 'fileurl' in lm.sql
passed()
# V1.39's getAllHr builds the rate test and sort. Only matching rates need the path checks.
hr=LibraryQueryMachine(); hr.handlers.pop(syms['getAllHr']); hr.row_callback=syms['db_song_row_callback']
hr.db.execute('alter table songtable add column samprate INTEGER')
hr.db.execute('update songtable set samprate=96000')
hr.db.executemany('insert into songtable(id,fileurl,samprate) values(?,?,?)',
                  [(7,'/mnt/mmc/Music/a.flac',87999),(8,'/mnt/mmc/Music/b.flac',88000),(9,'/mnt/mmc/Music/c.flac',192000)])
hr.word(payload_syms['library_music'],1)
hr.call(address=syms['getAllHr'],args=(),gap=0)
assert [r[0] for r in hr.results]==[9,2,8] and hr.sql.index('samprate >= 88000') < hr.sql.index('fileurl not like')
passed()
# Podcast paths are case insensitive and bounded by the top-level folder. Shared tags must use
# the music row for artwork, and untagged episodes must not create Unknown Artist/Album rows.
lm.db.executemany('insert into songtable(id,album,songer,albumsonger,fileurl) values(?,?,?,?,?)',[
    (10,'Shared','Shared','Shared','/mnt/mmc/pOdCaStS/Show/episode.mp3'),
    (11,'','','','/mnt/mmc/PODCASTS/untagged.mp3'),
    (12,'Music','Singer','Singer','/mnt/mmc/Podcasts Extra/song.mp3'),
    (13,'Nested','Singer','Singer','/mnt/mmc/Music/Podcasts/song.mp3'),
])
for scoped in (1,0):
    lm.word(payload_syms['library_music'],scoped)
    for column in ('album','songer','albumsonger'):
        query=f'select id,{column},fileurl from songtable group by {column} COLLATE NOCASE'
        lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(query),123,1),gap=0)
        if scoped:
            assert {r[0] for r in lm.results} == ({2,12,13} if column=='album' else {2,12}),lm.results
        else:
            assert any(r[0]==5 for r in lm.results) and any(not r[1] for r in lm.results)
# Genre/composer lists, their albums and song detail queries use the same pre-group scope.
for column in ('genre','composer'):
    lm.db.execute(f'alter table songtable add column {column}')
    lm.db.execute(f"update songtable set {column}=case when id in (6,11) then '' else album end")
    for query,want in ((f'select id,{column},fileurl from songtable group by {column} COLLATE NOCASE',{2,12,13}),
                       (f"select id,album,fileurl from songtable where {column}='Shared' group by album COLLATE NOCASE",{2}),
                       (f"select id,fileurl from songtable where {column}='Shared' and album='Shared'",{2}),
                       (f"select id,fileurl from songtable where ifnull({column},'')=''",set())):
        lm.word(payload_syms['library_music'],1)
        lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(query),123,1),gap=0)
        assert {r[0] for r in lm.results}==want,(query,lm.results)
# Direct song/history/Hi-Res loads retain only the music rows, in the requested order.
for order in ('id','id desc'):
    query=f'select id,fileurl from songtable order by {order}'
    lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(query),123,1),gap=0)
    assert [r[0] for r in lm.results]==sorted([2,12,13],reverse=order.endswith('desc'))
for column in ('genre','composer'): lm.db.execute(f'alter table songtable drop column {column}')
lm.db.execute('delete from songtable where id >= 10')
# Music staging applies the scope for stock queries and restores either caller state.
for scoped in (0,1):
    ms=MusicStageMachine(); ms.word(payload_syms['library_music'],scoped)
    rows=ms.call(address=payload_syms['staged_music'],args=(syms['getMusicByAlbum'],ms.string('Album'),ms.alloc(4),0),gap=0)
    assert ms.get(payload_syms['library_music'])==scoped and ms.query[:2]==('getMusicByAlbum','Album')
for loader,args in (('all_songs',(1,)),('songs_unsorted',(1,))):
    for scoped in (0,1):
        for result in (-1,0,2):
            ms=MusicLoadMachine(); ms.result=result; ms.word(payload_syms['library_music'],scoped)
            assert ms.call(address=payload_syms[loader],args=args,gap=0)==result
            assert ms.get(payload_syms['library_music'])==scoped
passed()
# Album Artist: an album without the tag lists under its artist (stock's albumsonger queries), a
# tagged one under its album artist; Coverflow's own grouping keeps the tag as it is.
lm.db.executemany('insert into songtable(id,album,songer,albumsonger,fileurl) values(?,?,?,?,?)',[(7,'Disintegration','The Cure','','/mnt/mmc/Music/D/CD1/1.flac'),
                  (8,'Wish','The Cure','The Cure','/mnt/mmc/Music/W/1.flac'),(9,'Guest','The Cure','Other','/mnt/mmc/Music/G/1.flac')])
lm.word(payload_syms['library_music'],0)
for query,want in (("select id,album,songer,fileurl,albumsonger from songtable where albumsonger like 'the cure' group by album COLLATE NOCASE",{7,8}),
                   ("select * from songtable where album like 'Disintegration' and albumsonger like 'The Cure'",{7}),
                   ('select * from songtable where albumsonger=""',{6}),
                   ("select id,album,songer,fileurl,albumsonger from songtable group by album COLLATE NOCASE,ifnull(albumsonger,'') COLLATE NOCASE,case ifnull(albumsonger,'') when '' then rtrim(fileurl,replace(fileurl,'/','')) end having album like 'Disintegration'",{7})):
    lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(query),123,1),gap=0)
    assert {r[0] for r in lm.results}==want and (lm.sql==query)==('ifnull(albumsonger' in query),(query,lm.sql,lm.results)
lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string('select id,albumsonger from songtable group by albumsonger COLLATE NOCASE'),123,1),gap=0)
assert sorted(r[1] for r in lm.results)==['','Author','Host','Other','Shared','The Cure','Writer'],lm.results
# An artist's albums tab: getAlbumByAlbumArtist runs its two queries through toolsQueryContentDbTable,
# rewritten and scoped the same way: Unknown Artist's albums are its songs' (neither tag).
for scoped,artist,want in ((0,'The Cure',{7,8}),(0,'',{6}),(1,'The Cure',{7,8}),(1,'',set())):
    lm.word(payload_syms['library_music'],scoped)
    try: lm.call(address=syms['getAlbumByAlbumArtist'],args=(lm.string(artist),),gap=0)
    except QueryDone: pass
    assert lm.content[1:]==(artist,1) and AA in lm.sql and {r[0] for r in lm.results}==want,(artist,lm.sql,lm.results)
    assert ('from songtable not indexed' in lm.sql)==bool(scoped and artist),lm.sql
lm.word(payload_syms['library_music'],1); lm.sql=None
assert lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string('select * from songtable'+' '*2048),123,1),gap=0)==-1
assert lm.sql is None
# Discovery is filtered before grouping, even when its tags collide with a main-library album.
# The unscoped path retains every row for explicit folder/playlist use; moving a keeper back
# into Music makes it visible on the next query, without deleting or retagging a database row.
lm.scope_tree={'/mnt/mmc':[('Discovery',4)],'/mnt/mmc/Discovery':[]}
lm.scope_markers={'/mnt/mmc/Discovery/database.ignore'}
lm.scope_scan()
lm.db.execute('delete from songtable')
for i,path in enumerate(discovery_paths):
    lm.db.execute('insert into songtable(id,album,songer,albumsonger,fileurl) values(?,?,?,?,?)',
                  (i,'Shared' if i in (0,5) else f'Album {i}','Artist','Artist',path))
queries=['select id,fileurl from songtable order by id',
         'select id,album,fileurl from songtable group by album COLLATE NOCASE',
         "select id,fileurl from songtable where songer='Artist' order by id"]
for scoped in (1,0,1):
    lm.word(payload_syms['library_music'],scoped)
    for query in queries:
        lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(query),123,1),gap=0)
        ids={r[0] for r in lm.results}
        assert ids==({2,3,4,5} if scoped else {0,1,2,3,4} if 'group by' in query else set(range(6))),lm.results
lm.db.execute("update songtable set fileurl='/mnt/mmc/Music/new-keeper.flac' where id=1")
lm.call(address=HOOKS['toolsQueryDbTable'][0],args=(lm.string('/mnt/data/database.db'),lm.string(queries[0]),123,1),gap=0)
assert {r[0] for r in lm.results}=={1,2,3,4,5}
assert lm.db.execute('select count(*) from songtable').fetchone()[0]==6
lm.db.close(); passed()
# The tab's stock row callback (0x50ab70) keeps a row only if its albumsonger (v[4]) is the name. The SQL found it
# case aside, so the check is case aside too (ARTIST_ALBUM_MATCH, build.py): one Artists row (COLLATE NOCASE) shows
# every spelling's albums. Stock dropped the other spelling's; another name is still dropped.
def artist_album_kept(m,artist,albumsonger):
    seen=[]
    def stop(u,addr,size,_):
        if addr in (0x50abf8,0x50ad84): seen.append(addr); u.emu_stop()  # past the check: kept, or dropped
    hook=m.u.hook_add(UC_HOOK_CODE,stop)
    values=m.alloc(20)
    for i,v in enumerate(('7','Unreleased','Florence Welch','/mnt/mmc/Apple Music/F/1.m4a',albumsonger)):
        m.word(values+4*i,m.string(v))
    for reg,v in ((UC_MIPS_REG_A0,m.string(artist)),(UC_MIPS_REG_A1,5),(UC_MIPS_REG_A2,values),(UC_MIPS_REG_A3,0),
                  (UC_MIPS_REG_T9,0x50ab70),(UC_MIPS_REG_SP,0x7000f000),(UC_MIPS_REG_RA,0x70000000)):
        m.u.reg_write(reg,v)
    m.u.emu_start(0x50ab70,0x70000000,count=200); m.u.hook_del(hook)
    return seen==[0x50abf8] if seen in ([0x50abf8],[0x50ad84]) else None
for patched in (1,0):
    am=Machine(patched=bool(patched))  # m stays the Albums test's, which the art keys use next
    for albumsonger,kept in (('Florence + The Machine',1),('Florence + the Machine',patched),('FLORENCE + THE MACHINE',patched),
                             ('Florence + The Machine Live',0),('Florence',0)):
        assert artist_album_kept(am,'Florence + The Machine',albumsonger)==bool(kept),(patched,albumsonger)
passed()
# The compiled marker walker and SQL wrapper share nearest-marker rules; filenames are literal
# prefixes (quotes, SQL wildcard characters and UTF-8), and scoped Coverflow SQL expands even
# outside a normal-library call. A library update refreshes both SQL and stored-list snapshots.
qm=LibraryQueryMachine()
qm.db.execute('delete from songtable')
marker_paths=['Music/a.flac','Singles/a.flac','Singles/Keep/a.flac','Singles Extra/a.flac',
              'Needledrop/a.flac',"Odd ' %_/a.flac",'日本語/a.flac','Discovery/a.flac']
qm.db.executemany('insert into songtable(id,album,songer,albumsonger,fileurl) values(?,?,?,?,?)',
    [(i,'Shared' if i in (0,1) else str(i),'Artist','Artist','/mnt/mmc/'+p) for i,p in enumerate(marker_paths)])
qm.scope_tree={'/mnt/mmc':[('Singles',4),('Needledrop',4),("Odd ' %_",4),('日本語',4)],
    '/mnt/mmc/Singles':[('Keep',4)],'/mnt/mmc/Singles/Keep':[],
    '/mnt/mmc/Needledrop':[],"/mnt/mmc/Odd ' %_":[],'/mnt/mmc/日本語':[]}
qm.scope_markers={p+'/database.ignore' for p in ('/mnt/mmc/Singles','/mnt/mmc/Needledrop',"/mnt/mmc/Odd ' %_",'/mnt/mmc/日本語')}
qm.scope_markers.add('/mnt/mmc/Singles/Keep/database.unignore'); qm.scope_scan()
assert sorted(qm.scope_files[SCOPE_RULES].decode().splitlines())==["0/mnt/mmc/Needledrop","0/mnt/mmc/Odd ' %_",
    '0/mnt/mmc/Singles','0/mnt/mmc/日本語','1/mnt/mmc/Singles/Keep'] and SCOPE_RULES+'.tmp' not in qm.scope_files
def marker_query(sql,scoped=1):
    qm.word(payload_syms['library_music'],scoped)
    qm.call(address=HOOKS['toolsQueryDbTable'][0],args=(qm.string('/mnt/data/database.db'),qm.string(sql),123,1),gap=0)
    return {r[0] for r in qm.results}
assert marker_query('select id,fileurl from songtable order by id')=={0,2,3,7}
assert marker_query('select id,fileurl from songtable order by id',0)==set(range(8))
assert marker_query('select id,fileurl from songtable where /*q2-library-scope*/1 order by id',0)=={0,2,3,7}
assert marker_query('select id,album from songtable group by album')=={0,2,3,7}
qm.scope_markers.remove('/mnt/mmc/Singles/database.ignore')
assert marker_query('select id,fileurl from songtable')=={0,2,3,7}
qm.scope_scan()
assert marker_query('select id,fileurl from songtable')=={0,1,2,3,7}
assert qm.db.execute('select count(*) from songtable').fetchone()[0]==8
qm.db.close(); passed()
for cls in (0xf00a,0xf008,0xf007,0xff20):
    q=SongsMachine(rows=3)
    q.found=q.items(q.get(syms['p_deque_showlist']))
    q.scope_tree={'/mnt/mmc':[('Singles',4)],'/mnt/mmc/Singles':[('Keep',4)],'/mnt/mmc/Singles/Keep':[]}
    q.scope_markers={'/mnt/mmc/Singles/database.ignore','/mnt/mmc/Singles/Keep/database.unignore'}; q.scope_scan()
    for i,path in enumerate(('Singles/a.flac','Singles/Keep/a.flac','Music/a.flac')):
        q.word(q.row(i)+O['REC_PATH'],q.string('/mnt/mmc/'+path))
        q.word(q.row(i)+O['REC_TITLE'],q.string('Tagged'))
    q.call(address=HOOKS['load_localclass_list'][0],args=(cls,0,0,0),gap=0)
    assert q.names(q.get(syms['p_deque_showlist']))==(['Row 0','Row 1','Row 2'] if cls==0xff20 else ['Row 1','Row 2'])
    passed()
# Their stock art cache names (/mnt/mmc/.sldp/<md5>0.jpg): a shared name adds the album artist,
# a name alone stays; the album page's big cover follows its row's cover task name.
for e in m.items(m.get(syms['p_deque_showlist']))[:2]: m.word(e+O['REC_ALBUM_ARTIST'],m.get(e+O['REC_NAME']))
art=payload_syms; buf=m.alloc(0x100)
keys=['Album\x1fBaroness','Album\x1fSTP','Other']
for i,want in enumerate(keys):
    m.call(address=art['ringnav_art_name'],args=(buf,0x100,i,0),gap=0); assert m.text(buf)==want
covers=[m.alloc(12) for _ in keys]
for c,k in zip(covers,keys): m.word(c+4,m.string(k))
m.word(syms['pdeq_albumcoverlist'],m.deque(covers))
for row,want in ((1,'Album\x1fSTP'),(2,'Album'),(9,'Album')):
    m.word(O['ALBUMINFO_ROW'],row); m.call(address=art['ringnav_art_header'],args=(buf,0x100,m.string('%s'),m.string('Album')),gap=0)
    assert m.text(buf)==want, row
passed()
# An artist's albums tab has one row of a shared name: it takes its album's key in the split
# order, by folder, else by album artist; a name alone, and the songs tab, stay stock's.
for path,artist,want in (('/p/x','Artist','Album\x1fBaroness'),('/z/x','STP','Album\x1fSTP'),('/z/x','Artist','Album')):
    m=ArtistMachine(page='localclass_page',cls=0xff01,rows=2); m.word(m.row(1)+O['REC_ALBUM'],m.string('Other'))
    m.word(m.row(0)+O['REC_PATH'],m.string(path)); m.word(m.row(0)+O['REC_ARTIST'],m.string(artist))
    m.split=[m.song('Baroness'),m.song('STP')]; m.word(m.split[1]+O['REC_PATH'],m.string('/q/STP'))
    for e in m.split: m.word(e+O['REC_ALBUM_ARTIST'],m.get(e+O['REC_NAME']))
    assert m.call(address=HOOKS['load_localartist_list'][0],args=(1,0,0,0),gap=0)==2
    # Run the stock Album-tab and page-return call sites, not just the key helper: left
    # unhooked, the worker writes a cache name the renderer never reads.
    m.mock('pthread_mutex_lock@GLIBC_2.0','pthread_mutex_unlock@GLIBC_2.0')
    m.cover_flags=0x101  # an old job completes between stock init and key renaming
    for site in (0x4aece0,0x4b0960,0x4b141c):
        m.u.reg_write(UC_MIPS_REG_SP,0x7000f000)
        m.u.reg_write(UC_MIPS_REG_V0,syms['p_deque_showlist'])
        m.u.reg_write(UC_MIPS_REG_T9,syms['albumcoverinfo_init'])
        m.u.emu_start(site,site+8,count=m.budget)
        assert m.u.reg_read(UC_MIPS_REG_PC)==site+8
        covers=m.items(m.get(syms['pdeq_albumcoverlist']))
        assert [m.text(m.get(c+4)) for c in covers]==[want,'Other'], hex(site)
        assert [m.get(c)&0xffff for c in covers]==[0 if want!='Album' else 0x101,0x101]
        assert [m.text(m.get(c+8)) for c in covers]==[path,'/p/Row 1']
    for i,k in enumerate((want,'Other')):
        m.u.reg_write(UC_MIPS_REG_GP,0xa40120)
        m.u.reg_write(UC_MIPS_REG_S1,buf); m.u.reg_write(UC_MIPS_REG_S2,i)
        m.u.reg_write(UC_MIPS_REG_V0,m.row(i)); m.u.reg_write(UC_MIPS_REG_A1,0x100)
        m.u.emu_start(0x4adcac,0x4adcc4,count=m.budget)
        assert m.u.reg_read(UC_MIPS_REG_PC)==0x4adcc4
        assert m.text(buf)==k, (path,artist,i,m.text(buf))
    m.call(address=HOOKS['load_localartist_list'][0],args=(0,0,0,0),gap=0)
    m.call(address=art['ringnav_artist_art_name'],args=(buf,0x100,0,m.string('Album')),gap=0); assert m.text(buf)=='Album'
passed()
# Artist albums: Coverflow (Display settings): the albums tab's split albums go to Coverflow once the artist page is
# up, once per page, so coming back from it shows the grid; Grid, the songs tab or another page leave it stock. Until
# then the artist page is unseen (opacity 0) and has no slide, so the Artists list cuts straight to the covers; once
# they are up it is shown under them with its slide back.
for on,tab,page,want in ((1,1,'artistinfo_page',[1]),(2,1,'artistinfo_page',[1]),(0,1,'artistinfo_page',[]),(1,0,'artistinfo_page',[]),(1,1,'localclass_page',[])):
    m=ArtistCoverflow(page='localclass_page',cls=0xff01,rows=2); m.handed=[]
    m.word(m.row(1)+O['REC_ALBUM'],m.string('Other album'))
    m.config['ARTISTCF']=str(on)
    m.split=[m.song('Baroness'),m.song('STP')]
    for r in m.split: m.word(r+O['REC_ALBUM_ARTIST'],m.get(r+O['REC_NAME']))
    m.found=[m.split[0]]; m.artist_page(page)
    m.call(address=HOOKS['load_localartist_list'][0],args=(tab,0,0,0),gap=0)
    assert m.veiled()==bool(want); m.advance(0)
    assert m.handed==want and m.shown(),(on,tab,page,m.handed)
    if want:  # back from Coverflow, the tab loads again on the same page: the grid stays, seen
        m.call(address=HOOKS['load_localartist_list'][0],args=(tab,0,0,0),gap=0); assert m.shown(); m.advance(0); assert len(m.handed)==1
        # The page gone, another at the same address gets Coverflow again.
        f,ctx=m.handler(m.top,O['EVT_DESTROY']); m.call(address=f,args=(ctx,m.event,0,0),gap=0)
        m.call(address=HOOKS['load_localartist_list'][0],args=(tab,0,0,0),gap=0); m.advance(0); assert len(m.handed)==2
    passed()
# A sliding page's first paint is its snapshot, so a recalled row is revealed at once, not by a glide.
m,w,es=walk(10,5,name='allmusic_page'); w2,es2=m.page_list(10,extent=1000,name='allmusic_page'); m.nodes[m.top]['anim_hint']=HINT
assert m.paint(w2)==0 and m.selected(w2)==5 and m.get(w2+O['SCROLL_Y'])==204
assert [c[0] for c in m.moved()]==['scroll_view_set_offset']; passed()

# Home is an ordinary list: the wheel walks all eight rows one by one, bumps at both ends and
# wraps after a pause, Return selects Now Playing, the bar spans the list's width and centre
# clicks the image.
m=Machine(); view,imgs=home_list(m); click_target(m,imgs[2])
m.paint(view)
assert m.selected(view)==0
for i in range(1,8):
    assert m.call()==11 and m.selected(view)==i
    top=m.get(view+O['SCROLL_Y'])
    assert 0<=i*SET0.home_row-top<=6*SET0.home_row and top<=SET0.home_row
assert top==SET0.home_row
m.paint(view); assert m.rounded[0]['rect']==(25,6*SET0.home_row+SET0.home_row//2-3,6,6)
assert m.call(gap=50)==11 and m.selected(view)==7   # bumped
assert m.call(gap=O['EDGE_PAUSE_MS'])==11 and m.selected(view)==0
assert m.call(O['KEY_PREV'],gap=50)==11 and m.selected(view)==0   # bumped
assert m.call(O['KEY_PREV'],gap=O['EDGE_PAUSE_MS'])==11 and m.selected(view)==7
for i in range(6,2,-1): assert m.call(O['KEY_PREV'])==11 and m.selected(view)==i
assert m.call(O['KEY_RETURN'])==11 and m.selected(view)==0 and not destinations(m)
for i in (1,2): assert m.call(gap=1000)==11 and m.selected(view)==i
assert not m.slides and m.confirm()==11 and m.dispatched()[0][1]==imgs[2]; passed()

# Boot: if Home's first paint comes before the screen is usable, no row is chosen or drawn. The
# status bar's next paint repaints the list, once, and Now Playing gets the bar.
m=Machine(); view,imgs=home_list(m); bar=m.node('window','system_bar'); m.word(syms['system_bar'],bar); m.word(bar+O['W_PARENT'],m.wm)
paint_bar=lambda: m.call(address=HOOKS['widget_on_paint_background'][0],args=(bar,m.canvas,0,0))
m.byte(syms['g_backlight_status'],0); m.paint(view); assert m.selected(view)==-1 and not m.drawn()
paint_bar(); assert ('widget_invalidate_force',view) not in [c[:2] for c in m.calls]
m.touch(); m.byte(syms['g_backlight_status'],1)
paint_bar(); assert ('widget_invalidate_force',view) in [c[:2] for c in m.calls]
m.paint(view); assert m.selected(view)==0 and m.rounded[0]['rect']==(25,SET0.home_row//2-3,6,6)
paint_bar(); assert ('widget_invalidate_force',view) not in [c[:2] for c in m.calls]; passed()

m=Machine(); view,imgs=home_list(m); click_target(m,imgs[2]); m.clip=(0,0,375,320)
m.paint(view)
half=O['CHEVRON_W']-25  # centre of the 50px image, as stock img_into
bar=lambda: []
assert m.rounded[0]['rect']==(25,SET0.home_row//2-3,6,6) and m.icons==bar()
assert loaded(m)==[] and m.clip==(0,0,375,320); passed()
m.call(); m.paint(view); assert m.selected(view)==1 and m.rounded[0]['rect'][1]>0 and m.icons==bar(); passed()  # follows the bar
# Drawn in touch mode too, with Home's bar, which touch never hides; none while stock
# multi-select hides its own.
m.touch(); m.paint(view); assert m.icons==bar() and m.selected(view)==1; passed()
m.byte(syms['g_navbar_status'],1); m.paint(view); assert not m.icons and not loaded(m); passed()
# Modern: Home's accent bar spans the list and the chevron rides it alone.
m=Machine(); m.config['THEME']='2'; view,imgs=home_list(m); click_target(m,imgs[2]); m.clip=(0,0,375,320)
m.paint(view)
cbar=lambda: [(HOME_LIST_W-half+O['HOME_CHEVRON_SHIFT'],m.sel()[1]+SET0.home_row//2,(0,0,HOME_LIST_W,7*SET0.home_row))]
assert m.sel()==(0,0,HOME_LIST_W,SET0.home_row) and m.icons==cbar() and not m.rounded
assert m.bands[1][4]==color_t(ACCENTS[0][0]) and loaded(m)==['list_into'] and m.clip==(0,0,375,320)
m.call(); m.paint(view); assert m.selected(view)==1 and m.sel()[1]>0 and m.icons==cbar(); passed()
# Playlists: every row follows the scroll, clipped to the viewport; the half-width
# Import/Export tiles get none.
m=Machine(); w,es=m.page_list(10,height=96,extent=480,name='playlist_page'); window(m,'playlist_page',w)
tile=m.entry(w,0); m.word(tile+O['W_W'],100); m.nodes[w]['children'].insert(0,tile)
for top in (0,24):
    m.word(w+O['SCROLL_Y'],top); m.paint(w)
    assert m.icons==[(240-half,48*i+24-top,(0,0,240,96)) for i in range(10)]; passed()
# Leaf lists, grids and windows whose rows stock already marks draw none.
for name in ('allmusic_page','albuminfo_page','artistinfo_page','album_page','folder_page',
             'localclass_page','localmusic_page','sysset_page'):
    m=Machine(); w,_=m.page_list(5,extent=240,name=name); window(m,name,w); m.paint(w)
    assert not m.icons and not loaded(m), name; passed()

# The status bar as built (ui/system_bar.bin), laid out by the stock row layouter
# (children_layouter_default, 0x63fd58) with every icon shown: the icons, 16px high and drawn
# centred in their 30px cells, and the title clear the glass's rounded top corners.
m=Machine(); m.mock('strtol@GLIBC_2.0','strstr@GLIBC_2.0'); m.mock('tk_calloc','tk_free',prefix='alloc:')
bar=asset_tree(m,STATUS_BAR); m.word(bar+O['W_W'],375)
views=[named(m,bar,n) for n in ('view_left','view_right')]
for v in views:
    layout=m.call(address=syms['children_layouter_default_create'],args=(0,0,0,0),gap=0)
    for param in re.fullmatch(r'default\((.*)\)',m.nodes[v]['asset']['children_layout'])[1].split(','):
        assert m.call(address=syms['children_layouter_set_param_str'],args=(layout,*map(m.string,param.split('=')),0),gap=0)==0
    m.word(v+O['W_CHILDREN_LAYOUT'],layout)
def laid_out():
    for v in views: native_row_layout(m,v)
    return [(signed(m.get(v+O['W_X']))+signed(m.get(c+O['W_X'])),m.get(c+O['W_W']),m.get(c+O['W_H'])) for v in views
            for c in m.nodes[v]['children'] if m.nodes[c]['visible']]
cells=laid_out()
inset=corner_inset((30-16)//2)
assert all(h==30 and inset<=x and x+w<=375-inset for x,w,h in cells), (inset,cells)
assert not any(m.get(c+O['W_Y']) for v in views for c in m.nodes[v]['children'] if m.nodes[c]['visible'])  # at y 0, which a look's rows (bar.icons) count from
title=named(m,bar,'label_clock'); x,w=m.get(title+O['W_X']),m.get(title+O['W_W'])
left,right=(cells[len(m.nodes[views[0]]['children'])-1],cells[len(m.nodes[views[0]]['children'])])
assert left[0]+left[1]<=x and x+w<=right[0] and x+w/2==375/2, (left,right,x,w); passed()
# Each Battery mode (bar_sync shows one of the three): the layout skips the hidden two, the
# battery ends at the icons' margin, a percentage's text clears the corner there, and with
# the plain Bluetooth glyph and Wi-Fi the group's ink stays CLOCK_GAP clear of the widest clock.
batt=[named(m,bar,n) for n in ('img_battery','label_battery','view_battery')]
for mode,want in enumerate((10,O['BATT_PCT_W'],O['BATT_BODY_W']+O['BATT_NUB_W']+O['BATT_GAP']+O['BATT_PCT_W'])):
    for i,b in enumerate(batt): m.nodes[b]['visible']=int(i==mode)
    cells=laid_out(); bt=cells[len(m.nodes[views[0]]['children'])]
    assert cells[-1][0]+cells[-1][1]==375-STATUS_MARGIN and cells[-1][1]==want, (mode,cells)
    if mode==1: assert corner_x((30-O['BATT_PCT_PX'])//2,O['BATT_PCT_PX'])<=STATUS_MARGIN
    ink=bt[0]+bt[1]-O['BT_REACH']
    assert ink>=375/2+CLOCK_TEXT/2+CLOCK_GAP and 375-STATUS_MARGIN-ink<=O['BATT_ROOM'], (mode,cells)
passed()

# Cycle the live Battery setting with the actual parent row layouter. Icon
# remains visible after Icon + Percent, so a width change must reposition it.
m.config={'BATTERY':'0','TIMETITLE':'1'}
m.word(bar+O['W_PARENT'],m.wm); m.word(syms['system_bar'],bar)
m.nodes[named(m,bar,'img_bt')]['visible']=0
m.nodes[named(m,bar,'img_wifi')]['visible']=0
slot=named(m,bar,'view_battery')
m.nodes[named(m,bar,'label_battery')]['text']='50%'
def paint_live_bar():
    m.call(address=HOOKS['widget_on_paint_background'][0],args=(bar,m.canvas,0,0),gap=0)
paint_live_bar()
idle=named(m,bar,'label_idle'); state=named(m,bar,'img_state'); eq=named(m,bar,'label_eq')
assert m.get(eq+O['W_W'])==28
assert all(m.nodes[eq]['asset'][f'style:{s}:font_size']=='16' for s in ('normal','disable','focused'))
clock_box=tuple(m.get(title+O[k]) for k in ('W_X','W_Y','W_W','W_H'))
# bar_sync shows the play state (here local's, mclGetPlayStatus: 2 playing, 3 paused) itself.
m.handlers.pop(syms['mclGetPlayStatus'],None)
m.advance(0); shown=(m.nodes[state]['visible'],m.nodes[state].get('image'))
for status,equalizer,icon in ((0,0,''),(2,0,'bar_play'),(3,0,'bar_pause'),(3,0,'bar_pause'),(0,1,''),(2,1,'bar_play'),(0,0,'')):
    m.word(0xa55cc4,status); m.nodes[eq]['visible']=equalizer
    paint_live_bar(); playing=int(bool(icon))
    # #116: a change made mid-paint repaints the whole bar once, after the frame.
    m.advance(0)
    now=(playing,m.nodes[state].get('image'))
    changed=shown[0]!=playing or (playing and shown[1]!=now[1])
    assert (('widget_invalidate_force',bar) in [c[:2] for c in m.calls])==changed, (status,icon)
    shown=now
    assert m.nodes[state]['visible']==playing and (not playing or m.nodes[state]['image']==icon)
    assert m.nodes[idle]['visible']==int(not playing and not equalizer)
    assert tuple(m.get(title+O[k]) for k in ('W_X','W_Y','W_W','W_H'))==clock_box
passed()
# Stock's 1 s tick (systembar_showface) hides img_state while its own player is stopped, as it
# is under a source app; the hook shows the payload's state again before any paint.
m.handlers[payload_syms['stock_showface_trampoline']]='stock_showface'
m.word(0xa55cc4,2); m.nodes[eq]['visible']=1; m.nodes[state]['visible']=0
assert m.call(address=HOOKS['systembar_showface'][0],args=(bar,0,0,0),gap=0)==0
assert ('stock_showface',bar) in [c[:2] for c in m.calls] and m.nodes[state]['visible']==1 and m.nodes[state]['image']=='bar_play'
passed()
for mode in (1,2,3,0,1,2,3,0):
    m.call(address=payload_syms['setting_click'],args=(2,m.event,0,0),gap=0)
    m.calls=[]; paint_live_bar(); m.advance(0,clear=False)
    assert ('widget_invalidate_force',bar) in [c[:2] for c in m.calls]  # the whole bar, after the frame
    if mode != 1:
        assert m.nodes[slot]['visible']
        assert m.get(slot+O['W_W'])==(O['BATT_INSIDE_W'] if mode==3 else O['BATT_BODY_W'])+O['BATT_NUB_W']+(O['BATT_GAP']+O['BATT_PCT_W'] if mode==2 else 0)
        assert signed(m.get(views[1]+O['W_X']))+signed(m.get(slot+O['W_X']))+m.get(slot+O['W_W'])==375-STATUS_MARGIN
passed()

# Fast-scroll letter (iPod): once the wheel ramp moves more than one row per detent on a long list,
# the selected row's first character (a-z upper-cased, leading spaces skipped) is drawn centred over
# the list on a translucent dark rounded square, LETTER_MS after the last detent a timer repaints it
# away, and every canvas text/fill/clip state it touched is restored. Stock draws none.
box=(120-O['LETTER_BOX']//2,48-O['LETTER_BOX']//2,O['LETTER_BOX'],O['LETTER_BOX'])
for virtual in (False,True):
    m,w,rs,es=letter_machine(virtual); before=canvas_state(m)
    slow=3  # one-row ticks 100ms apart before the ramp's second row
    for _ in range(slow): assert m.call(gap=100)==11; m.paint(w,gap=0); assert not m.letters   # step 1
    assert m.call(gap=100)==11 and m.selected(w)==slow+2; m.paint(w,gap=0)     # step 2
    assert m.letters==[dict(text='R',rect=box,color=0xffffffff,font=('default',O['LETTER_PX']),align=(1,1),
                            clip=(0,0,240,96))]
    fills=[r for r in m.rounded if r['kind']=='fill' and r['color']!=color_t(0xeeeeec)]  # not Minimal's selection card
    assert fills==[dict(kind='fill',rect=box,bg=0,color=O['LETTER_ALPHA']<<24|O['FILL_RGB'],
                        radius=O['LETTER_RADIUS'],width=None,clip=(0,0,240,96))]
    assert canvas_state(m)==before; passed()
    # A library list shows the letter its row sorts under: a leading article is skipped (ringnav_sort_key).
    for text,glyph in (('zeta','Z'),('  apple','A'),('Émile','Émile'[0]),('東京','東'),('9 lives','9'),('The Cure','C'),
                       ('Them Crooked Vultures','T'),('a Tribe','T'),('An Émile','Émile'[0]),('Anthrax','A'),('The','T')):
        m.nodes[selected_entry(m,w,rs,es)]['text']=text; m.paint(w,gap=0)
        assert [l['text'] for l in m.letters]==[glyph],text; passed()
    m.nodes[selected_entry(m,w,rs,es)]['text']='   '; m.paint(w,gap=0)
    assert not m.letters and canvas_state(m)==before; passed()
    m.nodes[selected_entry(m,w,rs,es)]['text']='row'
    # A further fast detent re-arms; the letter clears LETTER_MS after the last one.
    assert m.call(gap=100)==11; m.advance(O['LETTER_MS']-1); m.paint(w,gap=0); assert m.letters
    m.advance(1); assert any(c[:2]==('widget_invalidate_force',w) for c in m.calls)
    m.paint(w,gap=0); assert not m.letters and canvas_state(m)==before; passed()
# Native delivery is consumed too; closing during a press consumes its remaining release.
m=PlaylistEditMachine(); m.open_editor(); key=O['KEY_FWD_BTN']
assert m.call(key,address=HOOKS['widget_dispatch'][0],args=(m.view,m.event,0,0),event_type=O['EVT_KEY_LONG'],gap=0)==11
assert m.call(key,address=HOOKS['on_wm_keydown_before_fun'][0],event_type=O['EVT_KEY_DOWN_BEFORE'],gap=0)==11
m.close(); assert m.call(key,gap=0)==11
assert m.call(address=payload_syms['ple_key'],args=(key,3,0,0),gap=0)==0
assert not m.playback(); passed()
# Reopen an on-disk database, independently of the editor's record cache.
import tempfile
with tempfile.TemporaryDirectory() as directory:
    path=str(pathlib.Path(directory)/'database.db'); disk=sqlite3.connect(path)
    m.db.backup(disk); disk.close(); disk=sqlite3.connect(path)
    assert [r[0] for r in disk.execute('select filename from playlist where cd_num=0 and id>100 order by id')]==['B','A','C']
    disk.close()
passed()
# A success/error toast covering the editor also consumes media keys, without moving songs.
m=PlaylistEditMachine(); m.open_editor(); page=m.top; m.top=m.node('dialog','msginfo_dialog')
m.move(); assert m.order()==list('ABC') and not m.playback()
m.top=page; m.move(); assert m.order()==['B','A','C']; passed()
# A subsequent stock playback load takes the saved order; editing itself left the queue alone.
m=PlaylistEditMachine(); assert m.mutate()==1; m.open_editor()
assert m.names()==m.before_queue
songs=m.get(payload_syms['ple']+8); loads=m.get(payload_syms['playback_loads'])
m.call(address=syms['mclLoadPlayList'],args=(songs,0,0xff13,0),gap=0)
assert m.names()==['B','A','C'] and m.get(payload_syms['playback_loads'])==loads+1; passed()  # a card app's stream counts loads
# Explicit stock loading order also reaches export and later playback loads through the shared query hook.
m=LibraryQueryMachine(); m.db.execute('create table playlist(id,cd_num)')
m.db.executemany('insert into playlist values(?,?)',[(103,0),(101,0),(102,0),(100,0),(104,1)])
m.call(address=HOOKS['toolsQueryDbTable'][0],args=(m.string('/mnt/data/database.db'),m.string('select * from playlist where id > 100 and cd_num=0'),123,1),gap=0)
assert m.sql.endswith('order by id asc') and m.results==[(101,0),(102,0),(103,0)]; passed()

# Minimal: the art itself follows the playing track, when Home or the status bar paints, in
# the right panel beside the Split list: the Coverflow thumbnail until the player has parsed this
# track, then the player's cover. Nothing loads or draws for Now Playing.
theme='0'
CONFIG.clear(); CONFIG.update(THEME=theme); m=CoverflowMachine(); m.open(); m.top=m.home; CONFIG.clear()
bar=m.node('window','system_bar'); m.word(syms['system_bar'],bar)
for w in (bar,m.home): m.word(w+O['W_PARENT'],m.wm)
SPLIT=O['HOME_SPLIT_W']; PW=375-SPLIT
def art_image(w):  # no time passes, so the cover's pan (DRIFT_*) holds its phase until advanced
    m.call(address=HOOKS['widget_on_paint_background'][0],args=(w,m.canvas,0,0),gap=0)
    return m.nodes[m.art].get('image')
m.byte(syms['g_playcover_type'],1)
assert art_image(m.home).startswith('file:///mnt/mmc/.coverflow/') and m.get(m.list+O['W_W'])==SPLIT
m.u.mem_write(syms['g_lastcover_url'],b'/p/A\0'); assert art_image(bar)=='file:///tmp/coverpic.jpg'
m.nodes[m.art]['image']='unchanged'; assert art_image(m.home)=='unchanged'  # same track and cover
np=m.node('window','playing_page'); m.word(np+O['W_PARENT'],m.wm); m.top=np
m.u.mem_write(syms['g_lastcover_url'],b'/p/B\0'); art_image(np); art_image(bar)
assert not [c for c in m.calls if c[0] in ('widget_load_image','canvas_draw_image')]; m.top=m.home
m.u.mem_write(syms['g_lastcover_url'],b'/p/A\0')
m.byte(syms['g_playcover_type'],3); assert art_image(m.home).startswith('file:///mnt/mmc/.coverflow/'); passed()
# A cover with no pixels to pan (here none decode; on the device a 16-bit decode or one too long
# for DRIFT_TEXELS) stays still: sized to its proportions, just covering the panel (native fill
# then draws it whole), centred, and clipped to the panel from the background hook to the
# border hook, so it crops evenly and never stretches.
assert m.nodes[m.art].get('sensitive')==0
def geometry(): return [signed(m.get(m.art+O[k])) for k in ('W_X','W_Y','W_W','W_H')]
def cover(w,h):
    m.image_size=(w,h)
    m.u.mem_write(syms['g_lastcover_url'],b'/p/other\0'); art_image(m.home)
    m.u.mem_write(syms['g_lastcover_url'],b'/p/A\0'); art_image(m.home)
    return geometry()
def fit(w=290,h=290): return [SPLIT+int((PW-w)/2),int((290-h)/2),w,h]
for (w,h),want in (((300,300),fit()),((2*PW,580),fit(PW)),((600,400),fit(435)),((100,400),fit(PW,4*PW))):
    assert cover(w,h)==want,((w,h),geometry(),want)
passed()
m.clip=(0,0,375,320); m.word(m.canvas+O['CANVAS_X'],want[0]); m.word(m.canvas+O['CANVAS_Y'],30+want[1])
m.call(address=HOOKS['widget_on_paint_background'][0],args=(m.art,m.canvas,0,0),gap=0)
assert m.clip==(SPLIT,30,PW,290),m.clip
m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.art,m.canvas,0,0),gap=0); assert m.clip==(0,0,375,320)
# The list paints only left of the panel; the placeholder (no size) fills the panel.
m.word(m.canvas+O['CANVAS_X'],0); m.word(m.canvas+O['CANVAS_Y'],30+HOME_TOP)
m.call(address=HOOKS['widget_on_paint_background'][0],args=(m.list,m.canvas,0,0),gap=0)
assert m.clip==(0,30+HOME_TOP,SPLIT,7*SET0.home_row),m.clip
m.call(address=HOOKS['widget_on_paint_border'][0],args=(m.list,m.canvas,0,0),gap=0); assert m.clip==(0,0,375,320)
m.image_size=None
m.u.mem_write(syms['g_lastcover_url'],b'/p/none\0')
art_image(m.home); assert m.nodes[m.art]['image']=='default_album_home' and geometry()==[SPLIT,0,PW,290]; passed()
m.advance(O['DRIFT_TICK_MS']); art_image(m.home); assert not drifts(m)
assert cover(300,300)==fit(); art_image(m.home); m.advance(O['DRIFT_TICK_MS']); assert not drifts(m) and cover(300,300)==fit()
passed()
# Full: the art is hidden on the panel and never pans.
CONFIG.clear(); CONFIG.update(HOME='1'); m=CoverflowMachine(); m.open(); m.top=m.home; CONFIG.clear()
m.image_size=(300,300); m.byte(syms['g_playcover_type'],1); m.u.mem_write(syms['g_lastcover_url'],b'/p/A\0')
for _ in range(3): m.call(address=HOOKS['widget_on_paint_background'][0],args=(m.home,m.canvas,0,0))
assert not [t for t in m.timers.values() if t[1]==payload_syms['home_drift']] and not m.nodes[m.art]['visible']
assert [signed(m.get(m.art+O[k])) for k in ('W_X','W_Y','W_W','W_H')]==[SPLIT,0,PW,290]; passed()
