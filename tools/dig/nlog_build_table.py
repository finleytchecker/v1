"""Build the NLOG tidy training table from downloaded composite LAS (untrusted data: run with python3 -I).

Output (dataset dir):
  nlog_training.parquet  one row per 0.5 m (bin mean of native samples) inside a strat interval with >=1 standard curve
  nlog_curve_map.csv     vendor mnemonic -> standard curve table (from modules/fluid/nlog_curves.py)
  nlog_build_stats.json  counts used by the README
Usage: python3 -I nlog_build_table.py [n_procs]
"""
import sys, os, glob, json, collections, warnings, logging
sys.path.insert(0, '/home/user/V1/modules/fluid')       # trusted project code only
import numpy as np
import pandas as pd
import lasio
from nlog_curves import STANDARD, standard_name, to_standard_units, rows_for_csv, ALIASES

warnings.filterwarnings('ignore'); logging.disable(logging.CRITICAL)
D = '/home/user/V1/data/real/nlog-nl-wells/'
LD = D + 'las_composite/'
STEP = 0.5
sys.path.insert(0, '/home/user/V1/tools/dig')
from nlog_lith_map import MAP as LITH


def load_strat():
    s = pd.read_csv(D + 'thematic/nlog_stratstelsel_20260923.csv', sep=';', decimal=',', encoding='utf-8',
                    dtype={'STRAT_UNIT_CD': str})
    s = s[~s['STRAT_UNIT_CD'].isin(['FAULT', 'FLT_N', 'FLT_R'])]
    s = s[s['BOTTOM_AH'] > s['TOP_AH']]
    return s


def read_one(path):
    """-> DataFrame indexed by depth (m) with standard curves, plus info dict."""
    info = {'file': os.path.basename(path), 'ok': False, 'mnemonics': [], 'mapped': {}}
    try:
        las = lasio.read(path, ignore_header_errors=True)
    except Exception as e:
        info['err'] = str(e)[:100]; return None, info
    if not las.curves or len(las.curves) < 2:
        info['err'] = 'no curves'; return None, info
    idx_unit = (las.curves[0].unit or '').upper().replace(' ', '')
    depth = np.asarray(las.index, dtype=float)
    if idx_unit in ('F', 'FT', 'FEET', 'FOOT', "'"):
        depth = depth * 0.3048
    elif idx_unit not in ('M', 'METER', 'METERS', 'METRES', 'METRE', 'MTR', ''):
        info['err'] = 'index unit ' + idx_unit; return None, info
    info['mnemonics'] = [c.mnemonic for c in las.curves[1:]]
    cols = {}
    for c in las.curves[1:]:
        std = standard_name(c.mnemonic)
        if std is None:
            continue
        try:
            v = to_standard_units(std, np.asarray(c.data, dtype=float), c.unit, c.mnemonic)
        except Exception:
            continue
        if np.isfinite(v).sum() < 10:
            continue
        cols.setdefault(std, []).append((c.mnemonic, v))
    if not cols:
        info['err'] = 'no standard curves'; return None, info
    out = {}
    for std, lst in cols.items():
        names = ALIASES[std]
        def pri(x):
            from nlog_curves import base_name
            b = base_name(x[0]); return names.index(b) if b in names else 999
        lst.sort(key=pri)
        v = lst[0][1].copy()
        for _, w in lst[1:]:
            m = ~np.isfinite(v); v[m] = w[m]
        out[std] = v
        info['mapped'][std] = [n for n, _ in lst]
    df = pd.DataFrame(out)
    df['DEPTH_MD'] = depth
    df = df[np.isfinite(df['DEPTH_MD'])]
    df['DEPTH_MD'] = (np.round(df['DEPTH_MD'] / STEP) * STEP)
    df = df.groupby('DEPTH_MD').mean()
    info['ok'] = True; info['top'] = float(df.index.min()); info['bot'] = float(df.index.max())
    return df, info


def do_well(args):
    well, files, iv = args
    merged = None; infos = []
    for f in sorted(files, key=lambda p: -os.path.getsize(p)):      # largest file first = preferred
        df, info = read_one(f); infos.append(info)
        if df is None: continue
        merged = df if merged is None else merged.combine_first(df)
    if merged is None:
        return None, infos
    merged = merged.reindex(columns=STANDARD)
    merged = merged[merged.notna().any(axis=1)]
    d = merged.index.to_numpy(float)
    iv = iv.sort_values('TOP_AH')
    tops, bots = iv['TOP_AH'].to_numpy(float), iv['BOTTOM_AH'].to_numpy(float)
    k = np.searchsorted(tops, d, side='right') - 1
    ok = (k >= 0) & (d < bots[np.clip(k, 0, None)])
    merged = merged[ok]; k = k[ok]; d = d[ok]
    if not len(merged):
        return None, infos
    sub = iv.iloc[k]
    frac = (d - sub['TOP_AH'].to_numpy(float)) / (sub['BOTTOM_AH'].to_numpy(float) - sub['TOP_AH'].to_numpy(float))
    def lerp(a, b):
        return sub[a].to_numpy(float) + frac * (sub[b].to_numpy(float) - sub[a].to_numpy(float))
    res = merged.reset_index().astype({c: 'float32' for c in STANDARD})
    res.insert(0, 'WELL', well)
    res['FORMATION_CD'] = sub['STRAT_UNIT_CD'].to_numpy()
    res['FORMATION'] = sub['STRAT_UNIT_NM'].to_numpy()
    lc = [LITH.get(c, (None, None)) for c in res['FORMATION_CD']]
    res['lith_class'] = [x[0] for x in lc]
    res['lith_confidence'] = [x[1] or 'none' for x in lc]
    res['TVD_NAP'] = lerp('TV_TOP_NAP', 'TV_BOTTOM_NAP').astype('float32')
    res['X'] = lerp('X_TOP_UTM31_ED50', 'X_BOTTOM_UTM31_ED50')
    res['Y'] = lerp('Y_TOP_UTM31_ED50', 'Y_BOTTOM_UTM31_ED50')
    return res, infos


def main():
    nproc = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    strat = load_strat()
    brh = {x['shortName']: x for x in json.load(open(D + 'nlog_all_boreholes_metadata.json'))}
    files = collections.defaultdict(list)
    for p in glob.glob(LD + '*'):
        if p.endswith('.part'): continue
        files[os.path.basename(p).split('__')[0]].append(p)
    g = dict(tuple(strat.groupby('WELLBORE')))
    jobs = [(w, fs, g[w]) for w, fs in sorted(files.items()) if w in g]
    print('wells with LAS', len(files), 'with strat', len(jobs), flush=True)
    from multiprocessing import Pool
    parts, infos = [], []
    with Pool(nproc) as pool:
        for i, (res, inf) in enumerate(pool.imap_unordered(do_well, jobs, chunksize=1)):
            infos += inf
            if res is not None: parts.append(res)
            if i % 100 == 99: print(i + 1, flush=True)
    t = pd.concat(parts, ignore_index=True)
    t['well_fluid_result'] = t['WELL'].map(lambda w: brh.get(w, {}).get('resultCode'))
    t['ON_OFFSHORE'] = t['WELL'].map(lambda w: brh.get(w, {}).get('onOffshore'))
    cols = ['WELL', 'DEPTH_MD', 'TVD_NAP'] + STANDARD + ['FORMATION_CD', 'FORMATION', 'lith_class', 'lith_confidence',
                                                       'well_fluid_result', 'ON_OFFSHORE', 'X', 'Y']
    t = t[cols].sort_values(['WELL', 'DEPTH_MD']).reset_index(drop=True)
    for c in ['WELL', 'FORMATION_CD', 'FORMATION', 'lith_class', 'lith_confidence', 'well_fluid_result', 'ON_OFFSHORE']:
        t[c] = t[c].astype('category')
    t.to_parquet(D + 'nlog_training.parquet', compression='zstd', index=False)
    pd.DataFrame(rows_for_csv(), columns=['vendor_mnemonic', 'standard', 'priority', 'unit_rule']).to_csv(
        D + 'nlog_curve_map.csv', index=False)
    # stats
    seen = collections.Counter(); unmapped = collections.Counter()
    from nlog_curves import base_name, CURVE_MAP
    for inf in infos:
        for m in set(base_name(x) for x in inf.get('mnemonics', [])):
            (seen if m in CURVE_MAP else unmapped)[m] += 1
    wells = t['WELL'].nunique()
    cov_rows = {c: round(100 * float(t[c].notna().mean()), 1) for c in STANDARD}
    cov_wells = {c: int(t.groupby('WELL', observed=True)[c].apply(lambda s: s.notna().any()).sum()) for c in STANDARD}
    st = dict(wells=wells, rows=len(t), files_read=sum(1 for i in infos if i['ok']),
              files_failed=[(i['file'], i.get('err')) for i in infos if not i['ok']],
              rows_per_lith=t['lith_class'].astype(str).value_counts(dropna=False).to_dict(),
              rows_per_conf=t['lith_confidence'].value_counts().to_dict(),
              lith_x_conf=pd.crosstab(t['lith_class'].astype(str), t['lith_confidence']).to_dict(orient='index'),
              wells_per_fluid=t.groupby('well_fluid_result', observed=True)['WELL'].nunique().to_dict(),
              rows_per_fluid=t['well_fluid_result'].astype(str).value_counts().to_dict(),
              curve_cov_rows_pct=cov_rows, curve_cov_wells=cov_wells,
              rows_core5=int(t[['GR', 'RHOB', 'NPHI', 'DTC', 'RDEP']].notna().all(axis=1).sum()),
              wells_core5=int(t[['GR', 'RHOB', 'NPHI', 'DTC', 'RDEP']].notna().all(axis=1).groupby(t['WELL'], observed=True).any().sum()),
              top_unmapped_mnemonics=unmapped.most_common(60))
    json.dump(st, open(D + 'nlog_build_stats.json', 'w'), indent=1, default=str)
    print(json.dumps({k: v for k, v in st.items() if k not in ('files_failed', 'top_unmapped_mnemonics', 'lith_x_conf')}, indent=1, default=str))
    print('failed files', len(st['files_failed']))


if __name__ == '__main__':
    main()
