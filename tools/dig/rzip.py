# list / extract members of a remote zip via HTTP Range (supports zip64)
import urllib.error, sys, struct, zlib, urllib.request, ssl, os
ctx = ssl.create_default_context(cafile=os.environ.get('SSL_CERT_FILE','/root/.ccr/ca-bundle.crt'))
op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), urllib.request.ProxyHandler())
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
op2 = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), urllib.request.ProxyHandler(), NoRedir())
def resolve(url):
    if not url.startswith('figshare:'): return url
    try: op2.open('https://ndownloader.figshare.com/files/'+url.split(':')[1], timeout=60)
    except urllib.error.HTTPError as e: return e.headers['Location']
def rng(url, a, b):
    import time
    for k in range(6):
        try:
            u = resolve(url)
            r = urllib.request.Request(u, headers={'Range': f'bytes={a}-{b}'})
            d = op.open(r, timeout=180).read()
            if len(d) == b-a+1: return d
        except Exception as e:
            if k == 5: raise
        time.sleep(5*(k+1))
    raise IOError('short read')
def size(url):
    url = resolve(url)
    r = urllib.request.Request(url, headers={'Range': 'bytes=0-0'}); h = op.open(r, timeout=60).headers
    return int(h['Content-Range'].split('/')[-1]) if h.get('Content-Range') else int(h['Content-Length'])
def central(url):
    n = size(url); tail = rng(url, max(0, n-70000), n-1); base = n-len(tail)
    i = tail.rfind(b'PK\x05\x06'); cd_size, cd_off = struct.unpack('<II', tail[i+12:i+20]); cnt = struct.unpack('<H', tail[i+10:i+12])[0]
    j = tail.rfind(b'PK\x06\x06')
    if j >= 0: cnt, cd_size, cd_off = struct.unpack('<QQQ', tail[j+32:j+56])
    cd = rng(url, cd_off, cd_off+cd_size-1); p = 0; out = []
    while p < len(cd) and cd[p:p+4] == b'PK\x01\x02':
        meth = struct.unpack('<H', cd[p+10:p+12])[0]
        csz, usz = struct.unpack('<II', cd[p+20:p+28]); fl, el, cl = struct.unpack('<HHH', cd[p+28:p+34])
        off = struct.unpack('<I', cd[p+42:p+46])[0]; name = cd[p+46:p+46+fl].decode('utf8', 'replace')
        ex = cd[p+46+fl:p+46+fl+el]; q = 0
        while q < len(ex):
            hid, hl = struct.unpack('<HH', ex[q:q+4]); d = ex[q+4:q+4+hl]
            if hid == 1:
                k = 0
                if usz == 0xFFFFFFFF: usz = struct.unpack('<Q', d[k:k+8])[0]; k += 8
                if csz == 0xFFFFFFFF: csz = struct.unpack('<Q', d[k:k+8])[0]; k += 8
                if off == 0xFFFFFFFF: off = struct.unpack('<Q', d[k:k+8])[0]
            q += 4+hl
        out.append((name, usz, csz, off, meth)); p += 46+fl+el+cl
    return n, out
def extract(url, ent, dest):
    name, usz, csz, off, meth = ent
    h = rng(url, off, off+29); fl, el = struct.unpack('<HH', h[26:30]); start = off+30+fl+el
    os.makedirs(os.path.dirname(dest) or '.', exist_ok=True)
    d = zlib.decompressobj(-15) if meth == 8 else None
    with open(dest, 'wb') as f:
        pos = start; end = start+csz
        while pos < end:
            b = rng(url, pos, min(end, pos+(16<<20))-1); pos += len(b)
            f.write(d.decompress(b) if d else b)
        if d: f.write(d.flush())
if __name__ == '__main__':
    url = sys.argv[2]
    n, ents = central(url)
    if sys.argv[1] == 'list':
        print('ZIPSIZE', n, 'N', len(ents))
        for e in ents: print(e[1], e[0])
    else:  # extract url outdir pattern...
        outdir = sys.argv[3]; pats = sys.argv[4:]
        for e in ents:
            if any(e[0] == p or (p.endswith('*') and e[0].startswith(p[:-1])) for p in pats) and not e[0].endswith('/'):
                print('extract', e[0], e[1], flush=True); extract(url, e, os.path.join(outdir, e[0]))
