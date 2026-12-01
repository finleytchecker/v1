import sys, os, re, glob
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geosoft_grd import read_grd
src, dst = sys.argv[1], sys.argv[2]
os.makedirs(dst, exist_ok=True)
for blk in sorted(os.listdir(src)):
    fs = sorted(glob.glob(os.path.join(src, blk, '*.grd')))
    layers, tops, bots, hdr = [], [], [], None
    for f in fs:
        m = re.search(r'_(\d+\.\d)-(\d+\.\d)m|_(\d+\.\d)m\+', f)
        a, h = read_grd(f)
        if hdr is None: hdr = h
        assert (h['NE'], h['NV'], h['X0'], h['Y0']) == (hdr['NE'], hdr['NV'], hdr['X0'], hdr['Y0'])
        layers.append(a.astype('float32'))
        if m.group(1): tops.append(float(m.group(1))); bots.append(float(m.group(2)))
        else: tops.append(float(m.group(3))); bots.append(np.inf)
    st = np.stack(layers)
    out = os.path.join(dst, f'{blk}_resistivity_layers.npz')
    np.savez_compressed(out, resistivity_ohm_m=st, depth_top_m=np.array(tops), depth_bottom_m=np.array(bots),
        x0_utm10n=hdr['X0'], y0_utm10n=hdr['Y0'], cell_m=hdr['DE'], crs='EPSG:32610 (WGS84 UTM 10N)',
        note='array [layer, row(y, from Y0 upward), col(x, from X0)]; NaN = no data / below DOI')
    print(blk, st.shape, 'valid cells layer0', int(np.isfinite(st[0]).sum()), 'x', hdr['X0'], hdr['X0']+hdr['DE']*(hdr['NE']-1), 'y', hdr['Y0'], hdr['Y0']+hdr['DV']*(hdr['NV']-1), os.path.getsize(out))
