# pure-python Deflate64 (zip method 9) inflater; decodes raw member bytes in place given expected size + crc
import sys, os, zlib
LBASE=[3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,3]
LEXT=[0,0,0,0,0,0,0,0,1,1,1,1,2,2,2,2,3,3,3,3,4,4,4,4,5,5,5,5,16]
DBASE=[1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577,32769,49153]
DEXT=[0,0,0,0,1,1,2,2,3,3,4,4,5,5,6,6,7,7,8,8,9,9,10,10,11,11,12,12,13,13,14,14]
CLORD=[16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15]
class BR:
    # bit reader with sliding 4KB window to avoid big-int quadratic cost
    def __init__(s,d): s.d=d; s.base=0; s.p=0; s._load()
    def _load(s):
        s.n=int.from_bytes(s.d[s.base:s.base+4096],'little')
    def _norm(s):
        if s.p>=16384:
            k=s.p>>3; s.base+=k; s.p-=k*8; s._load()
    def bits(s,k):
        s._norm(); v=(s.n>>s.p)&((1<<k)-1); s.p+=k; return v
def build(lengths):
    # returns dict keyed by (len, reversed code) -> sym, as table maxbits
    mx=max(lengths) if lengths else 0
    bl=[0]*(mx+1)
    for l in lengths:
        if l: bl[l]+=1
    code=0; nxt=[0]*(mx+2)
    for b in range(1,mx+1):
        code=(code+bl[b-1])<<1 if b>1 else 0; 
        if b==1: code=0
        nxt[b]=code
    # standard canonical
    code=0; bl[0]=0; nxt=[0]*(mx+2)
    for b in range(1,mx+1): code=(code+bl[b-1])<<1; nxt[b]=code
    tbl=[None]*(1<<mx) if mx else []
    for sym,l in enumerate(lengths):
        if not l: continue
        c=nxt[l]; nxt[l]+=1
        r=int(format(c,'0%db'%l)[::-1],2)
        step=1<<l
        for i in range(r,1<<mx,step): tbl[i]=(sym,l)
    return tbl,mx
def dec(br,t):
    tbl,mx=t
    br._norm(); v=(br.n>>br.p)&((1<<mx)-1); sym,l=tbl[v]; br.p+=l; return sym
FIXL=build([8]*144+[9]*112+[7]*24+[8]*8); FIXD=build([5]*32)
def inflate64(data):
    br=BR(data); out=bytearray()
    while True:
        final=br.bits(1); typ=br.bits(2)
        if typ==0:
            br.p=(br.p+7)&~7; ln=br.bits(16); br.bits(16); br._norm(); s=br.base+(br.p>>3); out+=data[s:s+ln]; br.base=s+ln; br.p=0; br._load()
        else:
            if typ==1: lt,dt=FIXL,FIXD
            else:
                hl=br.bits(5)+257; hd=br.bits(5)+1; hc=br.bits(4)+4
                cl=[0]*19
                for i in range(hc): cl[CLORD[i]]=br.bits(3)
                ct=build(cl); L=[]
                while len(L)<hl+hd:
                    sy=dec(br,ct)
                    if sy<16: L.append(sy)
                    elif sy==16: L+= [L[-1]]*(3+br.bits(2))
                    elif sy==17: L+=[0]*(3+br.bits(3))
                    else: L+=[0]*(11+br.bits(7))
                lt=build(L[:hl]); dt=build(L[hl:])
            while True:
                sy=dec(br,lt)
                if sy<256: out.append(sy)
                elif sy==256: break
                else:
                    i=sy-257; ln=LBASE[i]+br.bits(LEXT[i])
                    di=dec(br,dt); dist=DBASE[di]+br.bits(DEXT[di])
                    st=len(out)-dist
                    if dist>=ln: out+=out[st:st+ln]
                    else:
                        for k in range(ln): out.append(out[st+k])
        if final: break
    return bytes(out)
if __name__=='__main__':
    # args: listfile with lines: path\tusz\tcrc
    for line in open(sys.argv[1]):
        p,usz,crc=line.rstrip('\n').split('\t'); usz=int(usz); crc=int(crc)
        if os.path.getsize(p)==usz: continue
        o=inflate64(open(p,'rb').read())
        if len(o)==usz and (zlib.crc32(o)&0xffffffff)==crc:
            open(p+'.tmp','wb').write(o); os.replace(p+'.tmp',p); print('ok',p,flush=True)
        else: print('BAD',p,len(o),usz,flush=True)
