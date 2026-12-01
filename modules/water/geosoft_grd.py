"""Minimal reader for Geosoft .grd (v2 header, optional zlib block compression), float32 only. Pure parsing, no execution."""
import struct, zlib, sys
import numpy as np
def read_grd(path):
    b = open(path, 'rb').read()
    ES, SF, NE, NV, KX = struct.unpack_from('<5i', b, 0)
    DE, DV, X0, Y0, ROT, ZBASE, ZMULT = struct.unpack_from('<7d', b, 20)
    comp = ES > 1024
    es = ES - 1024 if comp else ES
    assert es == 4, ('only float32 supported', ES)
    if not comp:
        raw = np.frombuffer(b, '<f4', NE*NV, 512)
    else:
        sig, ctype, nb, vpb = struct.unpack_from('<4i', b, 512)
        offs = struct.unpack_from('<%dq' % nb, b, 528)
        sizes = struct.unpack_from('<%di' % nb, b, 528 + 8*nb)
        out = []
        for o, s in zip(offs, sizes):
            blk = b[o:o+s]
            i = 16  # per-block header (type, ?, sizes)
            out.append(zlib.decompress(blk[i:]))
        raw = np.frombuffer(b''.join(out), '<f4')[:NE*NV]
    a = raw.reshape(NV, NE).astype('float64')
    a[raw.reshape(NV, NE) <= -1e32 * 0.99] = np.nan
    a = a / ZMULT + ZBASE
    if KX == -1: a = a.T
    return a, dict(NE=NE, NV=NV, KX=KX, DE=DE, DV=DV, X0=X0, Y0=Y0, ROT=ROT, ZBASE=ZBASE, ZMULT=ZMULT, compressed=comp)
if __name__ == '__main__':
    for p in sys.argv[1:]:
        a, h = read_grd(p)
        v = a[np.isfinite(a)]
        print(p.split('/')[-1], h, 'valid', v.size, 'p5/50/95', np.percentile(v, [5, 50, 95]).round(1) if v.size else None)
